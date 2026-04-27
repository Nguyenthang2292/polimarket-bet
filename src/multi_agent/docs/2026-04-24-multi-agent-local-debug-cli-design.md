# Multi-Agent Local Debug CLI Design

Date: 2026-04-24
Status: Approved for implementation handoff
Scope: Local-only debug interface for `src/multi_agent` with colored CLI logs, runtime controls, and signal visibility

## 1. Understanding Summary

- Build goal: create a simple local interface to test signals from `src/multi_agent` without relying on Telegram or the existing GUI.
- Primary users: developer/operator debugging agent behavior, market scanning, entry thresholds, and ensemble decisions.
- Operating mode: local process only, launched from terminal, with no web server and no remote deployment requirement.
- UI direction: terminal dashboard plus structured colored log stream.
- Priority outputs:
  - per-agent logs must be visually distinct,
  - market scan progress must be visible,
  - entry and consensus thresholds must be explicit,
  - execution path must clearly show dry-run vs real execution.

## 2. Why This Exists

Current `src/multi_agent/headless.py` can run the orchestrator, but it is still a runtime entrypoint, not a debugging surface. The orchestrator already exposes the right hooks for a local tool:

- `start()` / `stop()`
- `pause_agent()` / `resume_agent()`
- `force_evaluate()`
- `get_status()`
- `get_recent_signals()`
- `get_recent_consensus()`

The missing layer is a local operator surface that turns these runtime APIs and logs into something scannable while the process is alive.

## 3. Goals

- Run `src.multi_agent` locally in a single command.
- Show agent health, capital, recent signals, and recent consensus in one terminal view.
- Stream logs with stable color semantics so each agent is easy to track under load.
- Make scan, filter, and threshold decisions observable instead of implicit.
- Support fast debug actions without Telegram:
  - pause/resume agent,
  - force evaluate,
  - reset capital,
  - toggle focused log view,
  - switch dry-run emphasis.

## 4. Explicit Non-Goals

- No replacement for the existing Dear PyGui application.
- No browser UI.
- No remote control over ECS/AWS services.
- No persistence layer redesign.
- No strategy logic rewrite inside agents.
- No change to the actual decision thresholds in this design; this is a debug surface, not a trading-policy redesign.

## 5. Final Product Shape

The tool will be a new local entrypoint:

- File: `src/multi_agent/local_debug.py`
- Example launch:

```powershell
python -m src.multi_agent.local_debug --config control_config.yaml --log-level DEBUG
```

The runtime has two synchronized surfaces:

1. A terminal dashboard refreshed on a short interval.
2. A colored log stream rendered in the same terminal process via `RichLiveLogHandler` (see Section 15.4).

The dashboard is for current state. The log stream is for detailed chronology. Both surfaces share a single `rich.live.Live` context — logs are written through `live.console.print()`, never directly to stdout.

## 6. UX Decision

### 6.1 Chosen stack

- Rendering: `rich` (added as a formal runtime dependency in `pyproject.toml`)
- Log formatting: extend current CLI logging style in `src/observability/logging_setup.py`
- Runtime wiring: direct import of `AgentOrchestrator` and existing providers

### 6.2 Why `rich`

- Already aligned with the repo's current CLI logging direction.
- Good Windows terminal support.
- Enough for a lightweight TUI without introducing a heavier framework.
- Can render tables, panels, and live refresh while keeping implementation small.

### 6.3 Why not Dear PyGui

- User requirement is CLI-centric debugging.
- GUI is heavier than needed for quick signal testing.
- CLI keeps logs and controls in the same workflow as the runtime process.

## 7. Architecture

```text
LocalDebugApp
  |- DebugRuntime
  |   |- AgentOrchestrator
  |   |- GeminiAgentClient
  |   |- ExecutionGateway? (optional, follows current config)
  |   `- OpenPositionsProvider? (optional, follows current config)
  |
  |- DashboardRenderer
  |   |- HeaderPanel
  |   |- AgentsTable
  |   |- FocusMarketsPanel
  |   |- SignalsPanel
  |   `- ConsensusPanel
  |
  |- DebugEventRecorder          ← thread-safe; see Section 14
  |   |- recent market scans
  |   |- recent threshold evaluations
  |   |- recent signals
  |   `- recent execution attempts
  |
  |- DebugFilterState            ← owns filter/focus/pause state; consumed by renderer and bridge
  |   |- active_filter: str     (all | signals | thresholds | execution | errors)
  |   |- focused_agent: str | None
  |   `- log_frozen: bool
  |
  `- ColorLogBridge              ← rendering only; does not own filter state
      |- per-agent color mapping (lives here, not in logging_setup.py)
      `- event-type highlighting
```

`ColorLogBridge` is a rendering component. Filter state, focus state, and freeze controls are owned by `DebugFilterState` and passed in at render time. This keeps `ColorLogBridge` stateless and independently testable.

## 8. Runtime Flow

1. `local_debug.py` loads `.env` and `control_config.yaml` the same way `headless.py` does.
2. It builds `MultiAgentConfig`, `GeminiAgentClient`, optional notifier, optional execution gateway, and optional open-position provider.
3. It starts `AgentOrchestrator`.
4. It installs `RichLiveLogHandler` as an additional Python `logging.Handler` for this process only. The handler writes to `live.console` and feeds `DebugEventRecorder`.
5. A live refresh coroutine (`asyncio.create_task`) renders current runtime state every 500–1000 ms inside the `rich.live.Live` context.
6. A keyboard input thread (`threading.Thread`) reads keys via `msvcrt.getwch()` on Windows (or `sys.stdin` on other platforms) and places commands into an `asyncio.Queue`. The main event loop drains this queue and calls orchestrator APIs.
7. On shutdown (`q` key or SIGINT), the app cancels the refresh task, stops the orchestrator, joins the keyboard thread, and calls `live.__exit__()` to restore terminal state.

## 9. Dashboard Layout

The CLI is a single-screen dashboard with a fixed top summary and a rolling bottom activity area. Layout adapts to terminal width at render time.

```text
+----------------------------------------------------------------------------------+
| Multi-Agent Local Debug | mode=LIVE/DRY-RUN | config=control_config.yaml         |
| uptime=00:12:41 | overlap=ON | focus_size=3 | active_consensus=2 | log=DEBUG     |
| last_action=force_evaluate sniper (done: signal) 14:52:08                        |
+--------------------------------+-------------------------------+-----------------+
| Agents                         | Focus / Scan                  | Ensemble        |
| news_reader   HEALTHY  42%     | market-1  POLITICS  score=.82 | threshold=3     |
| sniper       DEGRADED  81%     | market-2  CRYPTO    score=.76 | min_avg=.00     |
| whale_hunter HEALTHY  20%      | market-3  SPORTS    score=.65 | weight=.00      |
+--------------------------------+-------------------------------+-----------------+
| Recent Signals                                                                     |
| 14:52:01 sniper       YES market-1 conf=.84 size=15.0 ttl=300                     |
| 14:52:04 arbitrage    NO  market-1 conf=.70 size=12.0 ttl=900                     |
| 14:52:09 whale_hunter YES market-1 conf=.76 size=18.0 ttl=600                     |
+----------------------------------------------------------------------------------+
| Thresholds / Decisions                                                              |
| market-1 coverage PASS 3/3 | count PASS 3/3 | avg_conf PASS .77 | decision YES   |
| market-4 coverage PASS 2/2 | count BLOCK 2/3 | decision NONE                     |
+----------------------------------------------------------------------------------+
| Live Logs                                                                           |
| [14:52:10] [sniper] raw_signal market=market-1 direction=YES confidence=0.84      |
| [14:52:10] [ensemble] consensus_check market=market-1 yes_votes=3 threshold=3      |
| [14:52:10] [exec] execution_dry_run market=market-1 side=YES stake=30.0            |
+----------------------------------------------------------------------------------+
| [q]quit [p]pause [l]log [f]filter [r]reset [tab]focus  1-6=eval  S+1-6=pause/resume |
+----------------------------------------------------------------------------------+
```

The header includes a `last_action` row that shows the result of the most recent keyboard-triggered action and clears after 5 seconds.

## 10. Panels

### 10.1 Header panel

Fields:

- runtime mode: `LIVE` or `DRY_RUN`
- config path
- uptime
- overlap enabled
- focus refresh interval
- active consensus count
- log level
- execution enabled
- last_action: most recent keyboard action result, clears after 5 s

### 10.2 Agents table

Columns:

- agent
- status
- interval
- last evaluated
- consecutive errors
- budget
- deployed
- utilization percent
- last signal summary

Status colors:

- `HEALTHY`: green
- `DEGRADED`: yellow
- `FAILED`: red
- paused: dim gray

### 10.3 Focus / scan panel

Purpose: show what markets the overlap coordinator and providers are currently evaluating.

Fields:

- market_id
- domain pool
- source agent(s)
- score
- yes_price
- liquidity
- question snippet
- freshness

### 10.4 Recent signals panel

Fields:

- time
- agent
- market
- direction
- confidence
- size
- ttl
- short reasoning tag if available

### 10.5 Threshold panel

Purpose: make hidden consensus gates explicit.

Per row:

- market
- overlap coverage result
- vote count result
- weighted vote result
- avg confidence result
- final action: `PASS`, `BLOCK`, `EXECUTED`, `DRY_RUN`, or `SKIPPED`

### 10.6 Live logs panel

Purpose: raw event stream for deep debugging.

Rules:

- newest at bottom
- rolling buffer, default 200 lines
- filter by agent or event tag via `DebugFilterState`
- temporary freeze supported so the user can inspect a burst

## 11. User Controls

Keyboard controls are intentionally small and local.

- `q`: quit
- `p`: pause/resume live dashboard refresh
- `l`: toggle compact/full log panel
- `1` to `6`: force evaluate the agent at that position in the agents table
- `Shift+1` to `Shift+6`: pause/resume the agent at that position
- `r`: reset all capital counters
- `f`: cycle log filter (`all`, `signals`, `thresholds`, `execution`, `errors`)
- `tab`: cycle panel focus

**Agent-to-key mapping:** keys `1`–`6` map to agents by their display order in the agents table, which reflects the order they appear in `control_config.yaml`. The footer hint line always shows the current mapping (e.g., `1=sniper 2=news_reader …`). If fewer than 6 agents are configured, the unused keys do nothing. More than 6 agents are supported in the table display but cannot be individually targeted by keyboard shortcuts in v1.

The footer hint line is always visible and shows the full current key mapping.

## 12. Logging Design

### 12.1 Base rule

All logs remain line-oriented and human-readable. JSON logs are not the primary output for this local tool.

### 12.2 Color ownership by logger

Per-agent color mapping lives in `debug_render.py` only. It is a debug-tool concern and must not be centralized into `logging_setup.py`, which serves the production runtime.

- `multi_agent.news_reader`: cyan
- `multi_agent.arbitrage`: yellow
- `multi_agent.sniper`: green
- `multi_agent.whale_hunter`: magenta
- `multi_agent.copycat`: blue
- `multi_agent.reader`: white
- `multi_agent.orchestrator`: bright white
- `multi_agent.ensemble_voter`: bold bright white
- `multi_agent.execution_gateway` and execution path: red on failure, green on success

### 12.3 Color semantics by event outcome

- `PASS`: bright green
- `BLOCK`: bright red
- `SKIP`: yellow
- `INFO`: cyan or default logger color
- `RECOVERED`: green
- `DEGRADED`: yellow
- `FAILED`: red

### 12.4 Line format

```text
HH:MM:SS | LEVEL | AGENT/EVENT | message key=value ...
```

Example:

```text
14:52:10 | INFO  | sniper         | raw_signal market=market-1 direction=YES confidence=0.84 size=15.0
14:52:10 | INFO  | ensemble       | threshold_check market=market-1 coverage=PASS count=PASS avg_conf=PASS
14:52:10 | INFO  | execution      | execution_dry_run market=market-1 side=YES stake=30.0
14:52:14 | WARN  | whale_hunter   | provider_error error=timeout retry=1
```

## 13. Required New Debug Events

This tool is only useful if the runtime emits explicit debug events. The following event names are required.

### 13.1 Market scan events

- `market_scan_start agent=... fetch_limit=...`
- `market_candidate agent=... market=... yes_price=... liquidity=... score=...`
- `market_candidate_skip agent=... market=... reason=expired|low_liquidity|invalid`
- `market_scan_done agent=... candidate_count=...`

### 13.2 Agent signal events

- `raw_signal agent=... market=... direction=... confidence=... size=...`
- `raw_signal_skip agent=... market=... reason=missing_direction|missing_market_id|no_data`
- `gemini_filter_result agent=... market=... result=PASS|BLOCK adjustment=...`

### 13.3 Threshold and consensus events

- `threshold_check market=... coverage=PASS|BLOCK coverage_count=... required_coverage=...`
- `vote_check market=... direction=... votes=... threshold=... result=PASS|BLOCK`
- `weight_check market=... direction=... total_weight=... required=... result=PASS|BLOCK`
- `avg_conf_check market=... direction=... avg_conf=... required=... result=PASS|BLOCK`
- `consensus_check market=... direction=... result=PASS|BLOCK contributors=...`
- `consensus_opened market=... direction=... size=... avg_conf=...`
- `consensus_closed market=... source=... released=...`

### 13.4 Execution events

- `execution_attempt market=... side=... stake=... mode=live|dry_run`
- `execution_dry_run market=... side=... stake=...`
- `execution_success market=... order_id=... fill_price=... fill_size=...`
- `execution_failed market=... error=...`
- `execution_circuit_open failures=...`

### 13.5 Runtime control events

- `agent_paused name=...`
- `agent_resumed name=...`
- `capital_reset_all`
- `capital_reset name=...`
- `force_evaluate_start agent=...`
- `force_evaluate_done agent=... result=signal|none|error`

## 14. Data Collection Layer

The dashboard should not parse rendered log lines to derive state. It needs an explicit recorder object.

`DebugEventRecorder` will keep rolling in-memory buffers for:

- recent scan candidates
- recent threshold checks
- recent signals
- recent decisions
- recent execution attempts
- recent errors

Retention defaults:

- signals: 500
- threshold checks: 500
- scan candidates: 500
- execution attempts: 200
- errors: 200

**Thread safety:** `DebugEventRecorder` is written from multiple asyncio coroutines (one per agent) and read from the dashboard refresh coroutine. All buffers must use `collections.deque(maxlen=N)`, which is safe for single-threaded asyncio. If the keyboard thread ever needs to read recorder state directly, access must go through `asyncio.run_coroutine_threadsafe` or a dedicated snapshot method called only from the event loop.

## 15. Integration Points in Existing Code

### 15.1 `src/multi_agent/headless.py`

The following functions must be extracted into `src/multi_agent/bootstrap.py` so both `headless.py` and `local_debug.py` can import them without duplication:

- `load_env()` — dotenv loading and validation
- `load_control_config(path)` — YAML parse and `MultiAgentConfig` construction
- `build_execution_gateway(config)` — optional gateway creation
- `build_open_positions_provider(config)` — optional provider creation
- `install_signal_handlers(stop_fn)` — SIGINT/SIGTERM wiring

`headless.py` is then refactored to import from `bootstrap.py`. `local_debug.py` imports the same functions.

### 15.2 `src/multi_agent/orchestrator.py`

Reuse directly:

- lifecycle
- status APIs
- recent signals and consensus APIs
- force evaluate
- pause/resume

### 15.3 Providers and agents

Add targeted debug log lines at:

- provider candidate fetch points
- signal normalization points
- filter pass/block points
- consensus gate decisions

### 15.4 `src/observability/logging_setup.py`

Extend, do not replace.

The local debug CLI installs one additional `logging.Handler` for this process only: `RichLiveLogHandler`. This handler must be implemented in `debug_render.py`, not in `logging_setup.py`.

```python
class RichLiveLogHandler(logging.Handler):
    """Forwards log records into a rich.live.Live context and DebugEventRecorder."""

    def __init__(self, live: Live, recorder: DebugEventRecorder, filter_state: DebugFilterState) -> None:
        super().__init__()
        self._live = live
        self._recorder = recorder
        self._filter_state = filter_state

    def emit(self, record: logging.LogRecord) -> None:
        if self._filter_state.log_frozen:
            return
        text = self.format(record)
        colored = ColorLogBridge.apply(text, record)
        self._live.console.print(colored)   # thread-safe write into live context
        self._recorder.record_log(record)
```

This is the only mechanism by which log output reaches the terminal inside the `Live` context. Direct writes to stdout or standard handlers must be suppressed for `multi_agent.*` loggers while the debug CLI is running.

## 16. Configuration

New optional env vars:

- `MULTI_AGENT_DEBUG_REFRESH_MS`
- `MULTI_AGENT_DEBUG_MAX_LOG_LINES`
- `MULTI_AGENT_DEBUG_FILTER`
- `MULTI_AGENT_DEBUG_COMPACT`

New optional CLI args:

- `--config <path>`
- `--log-level <level>`
- `--refresh-ms <int>`
- `--agent <name>` to highlight one agent
- `--compact`

No new YAML schema is required for v1.

## 17. Error Handling

- Missing credentials: fail fast before dashboard startup, same as `headless.py`.
- Rich import failure: fall back to plain ANSI/minimal table rendering.
- Provider failure: log error, preserve dashboard, continue next cycle.
- Refresh render error: catch, log once, keep runtime alive.
- Keyboard input on Windows: use `msvcrt.getwch()` in the keyboard thread (see Section 26). This is the chosen approach for v1. `Shift+N` detection uses `msvcrt` scan codes. If `msvcrt` is unavailable (non-Windows), fall back to reading `sys.stdin` line by line; Shift-key combinations degrade to unsupported in that mode.

## 18. Performance Constraints

- Dashboard refresh must not block agent runtime.
- Log formatting must remain cheap under bursty scans.
- No polling loop inside the dashboard should query external APIs directly; all external work must stay inside orchestrator/providers.
- The dashboard should read cached runtime state only.

## 19. Security / Safety

- The tool is local-only and assumes trusted operator use.
- It must visually differentiate `execution_enabled=true` from dry-run mode.
- It must show when real execution is active before any order attempts appear.
- It must not print raw secrets from env/config into the dashboard or logs.

## 20. Implementation Plan

### Phase 1 - Bootstrap

- Extract `src/multi_agent/bootstrap.py` from `headless.py`.
- Add `src/multi_agent/local_debug.py`.
- Add `MockOrchestrator` in `tests/multi_agent/mock_orchestrator.py` with the same API surface as `AgentOrchestrator`. Used to unit test the debug UI without a live runtime.
- Start orchestrator and render a minimal header plus agent table.

### Phase 2 - Recorder and panels

- Add `DebugEventRecorder` and `DebugFilterState` in `debug_recorder.py`.
- Wire recent signals and consensus into panels.
- Add live refresh layout with `rich.live.Live`.
- Install `RichLiveLogHandler` and verify log output routes through `live.console`.

### Phase 3 - Instrumentation

- Add structured debug logs in providers, agents, and `EnsembleVoter`.
- Emit explicit threshold events.
- Add execution path events.

### Phase 4 - Controls

- Add keyboard thread with `msvcrt.getwch()`.
- Add force evaluate and pause/resume keyboard controls.
- Add capital reset action.
- Add log filtering and compact mode.
- Add `last_action` row to header panel.

### Phase 5 - Hardening

- Verify shutdown behavior: `q` key and SIGINT both cleanly cancel refresh task, stop orchestrator, join keyboard thread, and restore terminal.
- Test Windows terminal compatibility for color rendering and keyboard input.
- Tune buffer sizes and refresh interval.

## 21. Test Plan

### Mock tier

- `MockOrchestrator` in `tests/multi_agent/mock_orchestrator.py` implements the same API surface as `AgentOrchestrator` and emits pre-scripted signals, consensus results, and status on demand.
- All panel renderer and recorder tests use `MockOrchestrator` — no live agents, no API keys required.

### Unit tests

- recorder stores and evicts events correctly
- recorder is safe under concurrent coroutine writes (asyncio)
- `DebugFilterState` transitions are correct (cycle filter, toggle freeze)
- panel renderers tolerate empty state (no crash on zero signals, zero agents)
- color mapper assigns stable colors per logger name
- `RichLiveLogHandler.emit()` respects `log_frozen` flag
- keyboard action handlers call `MockOrchestrator` APIs correctly
- agent-to-key mapping resolves correctly for 1–6 agents

### Integration tests

- local debug app starts and stops `MockOrchestrator` cleanly
- force evaluate updates recent signal panel
- threshold debug events appear when consensus is blocked
- dry-run execution path logs `execution_dry_run`

### Manual checks

- run with real config in dry-run mode
- verify each agent has distinct color identity
- verify bursty logs remain readable
- verify threshold line clearly states why a market passed or failed
- verify active live execution is impossible to mistake for dry-run
- verify `q` key and Ctrl+C both leave terminal in clean state

## 22. Acceptance Criteria

Implementation is accepted when:

- one terminal command starts the local debug interface,
- all active agents are visible in a single dashboard,
- logs are color-separated by agent and outcome,
- market scans are visible,
- threshold pass/block reasons are visible,
- recent signals and recent consensus are visible,
- force evaluate and pause/resume work locally,
- shutdown is clean and does not leave the terminal in a broken state.

## 23. File Plan

- New: `src/multi_agent/local_debug.py`
- New: `src/multi_agent/bootstrap.py` (extracted from `headless.py`)
- New: `src/multi_agent/debug_runtime.py`
- New: `src/multi_agent/debug_recorder.py` (contains `DebugEventRecorder` and `DebugFilterState`)
- New: `src/multi_agent/debug_render.py` (contains `DashboardRenderer`, `ColorLogBridge`, `RichLiveLogHandler`)
- New: `tests/multi_agent/mock_orchestrator.py`
- Update: `src/multi_agent/headless.py` (import from `bootstrap.py`)
- Update: `src/multi_agent/orchestrator.py`
- Update: `src/multi_agent/ensemble_voter.py`
- Update: selected files in `src/multi_agent/agents/`
- Update: selected files in `src/multi_agent/providers/`
- No change to `src/observability/logging_setup.py` required (color mapping stays in `debug_render.py`)

## 24. Decision Log

### D1 - CLI dashboard instead of GUI

- Decision: build a terminal-native interface.
- Why: aligns with the user's debug workflow and the requirement for colored CLI logs.

### D2 - `rich` instead of a heavier TUI framework

- Decision: use `rich` live rendering.
- Why: enough structure for tables/panels with lower integration cost.

### D3 - Explicit threshold events

- Decision: log pass/block checks as first-class debug events.
- Why: consensus bugs are hard to diagnose when thresholds remain implicit.

### D4 - Recorder object instead of log parsing

- Decision: store structured runtime debug events separately from rendered logs.
- Why: dashboard state must be deterministic and not depend on string parsing.

### D5 - Reuse orchestrator APIs rather than wrapping subprocesses

- Decision: run in-process with direct imports.
- Why: simpler control path, lower latency, fewer synchronization issues.

### D6 - `rich` added as runtime dependency

- Decision: add `rich` to `pyproject.toml` as a formal runtime dependency, not dev-only.
- Why: `local_debug.py` is an operator-facing entrypoint, not a test tool. It runs in any environment where the package is installed.

### D7 - Per-agent color mapping lives in `debug_render.py` only

- Decision: color assignments for agents stay in `debug_render.py` and are never centralized into `logging_setup.py`.
- Why: color mapping is a debug-surface concern. Production logging must not depend on debug configuration. `logging_setup.py` serves the full runtime including ECS deployments where per-agent coloring is meaningless.

### D8 - `force_evaluate()` surfaces a `last_action` row in the header

- Decision: keyboard-triggered actions (force evaluate, pause, resume, reset) update a `last_action` field in the header panel, which auto-clears after 5 seconds.
- Why: log output from a force evaluate may scroll past quickly under high log volume. A stable header row gives the operator confirmation without requiring them to spot the log line.

### D9 - Windows keyboard input via `msvcrt.getwch()` in a dedicated thread

- Decision: keyboard input is handled by `msvcrt.getwch()` on Windows in a `threading.Thread`. Commands are placed into an `asyncio.Queue` consumed by the main event loop.
- Why: `msvcrt` is the standard Windows approach for non-blocking single-character reads without requiring `curses`. The thread/queue boundary keeps keyboard handling off the async event loop.

### D10 - `DebugFilterState` is a separate object, not part of `ColorLogBridge`

- Decision: filter state, focus state, and log-freeze state are owned by `DebugFilterState`. `ColorLogBridge` is a stateless rendering component that receives filter state as a parameter.
- Why: mixing state management into a rendering component makes both harder to test. `ColorLogBridge` can be unit tested with any filter state without instantiating a live session.

### D11 - Bootstrap helpers extracted into `bootstrap.py`

- Decision: env loading, config loading, gateway creation, provider creation, and signal handler installation are extracted from `headless.py` into `src/multi_agent/bootstrap.py`.
- Why: `local_debug.py` needs the same setup as `headless.py`. Extraction prevents copy-paste divergence and makes the shared startup path testable in isolation.

## 25. Open Questions

All previously open questions are now resolved:

- `rich` in `pyproject.toml`: **resolved** — added as runtime dep (D6).
- Per-agent color mapping location: **resolved** — `debug_render.py` only (D7).
- `force_evaluate()` toast: **resolved** — `last_action` row in header, clears after 5 s (D8).

## 26. Concurrency Model

This section defines the threading and async structure. It must be understood before Phase 1 begins.

### 26.1 Overview

```text
Process
  └── asyncio event loop (main thread)
        ├── orchestrator coroutines (one per agent, scheduling, polling)
        ├── refresh_task: asyncio.create_task (500–1000 ms interval)
        │     reads DebugEventRecorder and AgentOrchestrator.get_status()
        │     renders DashboardRenderer inside rich.live.Live context
        └── command_queue: asyncio.Queue
              drained each loop iteration → calls orchestrator APIs

  └── keyboard_thread: threading.Thread (daemon=True)
        reads msvcrt.getwch() on Windows (blocking, per character)
        calls asyncio.run_coroutine_threadsafe(queue.put(cmd), loop)
        terminates when a sentinel value is placed in the queue
```

### 26.2 Why this structure

- The orchestrator and refresh task are both async. They share the event loop without blocking each other because refresh is a coroutine that awaits a short sleep between renders.
- Keyboard input is blocking by nature on Windows (`msvcrt.getwch()` blocks until a key is pressed). Running it in a daemon thread avoids blocking the event loop.
- The `asyncio.Queue` bridge ensures keyboard commands are processed on the event loop thread, so orchestrator API calls never happen from a foreign thread.

### 26.3 `DebugEventRecorder` concurrency

- All agent coroutines run on the same asyncio event loop (single-threaded async). Writing to `DebugEventRecorder` from agent coroutines is safe without locks as long as no `await` point exists inside a recorder write.
- `collections.deque(maxlen=N)` is used for all buffers. Deque appends are atomic in CPython under the GIL.
- The keyboard thread must never write to `DebugEventRecorder` directly. Any keyboard-triggered state change goes through `asyncio.Queue` and is applied on the event loop.

### 26.4 Shutdown sequence

1. `q` key or SIGINT places a shutdown sentinel in `command_queue`.
2. The event loop drains the queue, sees the sentinel, and calls `orchestrator.stop()`.
3. `refresh_task` is cancelled and awaited.
4. A shutdown event is set; the keyboard thread checks this event and exits.
5. `keyboard_thread.join(timeout=2)` is called.
6. `live.__exit__()` is called to restore terminal state.
7. The process exits with code 0.

SIGINT must be handled via `loop.add_signal_handler` (not `signal.signal`) so it integrates with the asyncio event loop cleanly on platforms that support it. On Windows, SIGINT from Ctrl+C is delivered to the main thread and must be caught in a `try/except KeyboardInterrupt` wrapping the `loop.run_until_complete()` call.
