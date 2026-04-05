# Paper Monitoring Enhancements - Design Spec
**Date:** 2026-03-28
**Status:** Design Complete / Ready for Implementation
**Files likely affected:** `src/gui/panels/paper.py`, `src/gui/poller.py`, `src/gui/models/log_capture.py`, `src/gui/__main__.py`, `src/paper_trading/resolver.py`, `src/pipeline/decision_engine.py`, `src/enrichment/worker.py`, `src/execution/worker.py` or equivalent decision/execution publish points, related tests

---

## Understanding Summary

- Extend the `PAPER` tab into a dedicated monitoring surface for Paper Trading.
- Add `Paper Engine: RUNNING / STOPPED` so the operator can tell whether the paper workflow is alive.
- Show continuous signal-scan activity in the terminal and also in a Paper-specific log area in the GUI.
- Show why a signal was selected or skipped, including fields such as `confidence`, `agreement_ratio`, `source_quality`, and decision reasons.
- Show API status for `grok` and `gemini` using `IDLE / RUNNING / OK / ERROR`.
- Keep all of this inside the `PAPER` tab only; the existing `LOGS` tab remains general-purpose.
- Limit Paper log history to the latest 20 lines to keep the UI compact.

---

## Assumptions

- `paper_mode` is the feature gate. If it is off, monitoring widgets can render but should show inactive or disabled state.
- "Paper Engine" means the background paper loop is available and running, not merely that the `PAPER` tab is visible.
- "Continuous scanning" means periodic background cycles driven by existing worker or poller loops, not a blocking tight loop on the UI thread.
- We can safely introduce new event-bus event types and structured payloads without changing backend trade logic.
- Existing `structlog` capture already preserves structured `data`, so Paper log filtering can prefer metadata over string matching.
- The operator only needs recent operational visibility, not long-term log persistence in the GUI.

---

## Non-Goals

- No new top-level tab or dashboard outside `PAPER`.
- No new external dependency.
- No redesign of live trading execution behavior.
- No persistence of API status or Paper log history across restarts.
- No attempt to rebuild the entire pipeline observability model; only the minimal events required for the `PAPER` tab.

---

## Design Approaches

### Recommended: Structured Paper Events + Dedicated Paper View Model

Add explicit event types for Paper monitoring such as `PAPER_STATUS`, `PAPER_SCAN_EVENT`, `PAPER_SIGNAL_EVENT`, and `PAPER_API_STATUS`. The `PAPER` tab subscribes to these events and keeps a small in-memory view state for engine status, latest signals, selected signal detail, API state, and the last 20 relevant logs.

Why this is recommended:
- Avoids brittle parsing of free-form log strings.
- Makes API status and signal reasoning first-class data instead of display-only text.
- Keeps the implementation incremental because the event bus is already thread-safe and lightweight.
- Minimizes coupling between the general `LOGS` tab and the new Paper-specific monitoring surface.

Trade-offs:
- Requires touching multiple publish points to emit structured events.
- Needs a small amount of duplicated reporting logic near worker and resolver boundaries.

### Alternative: Derive Everything From `LOG_LINE`

Emit more detailed log messages and let the `PAPER` tab filter and parse them.

Why it is weaker:
- Parsing message text is fragile.
- Harder to guarantee accurate API state transitions like `RUNNING -> OK`.
- Harder to keep signal detail and latest-signal table synchronized.

### Alternative: Poll Repositories Only

Render the `PAPER` tab solely from repository reads plus a few boolean flags.

Why it is incomplete:
- Repository state cannot explain transient scan cycles, API in-flight state, or skip reasons cleanly.
- It misses operational visibility during the enrichment and decision path.

Decision: choose the structured-event approach.

---

## Decision Log

| ID | Decision | Alternatives considered | Why chosen |
|---|---|---|---|
| D1 | Keep all monitoring inside `PAPER` | New monitoring tab, split between `PAPER` and `LOGS` | Matches user request and reduces navigation overhead |
| D2 | Use structured event-bus payloads for Paper monitoring | Parse `LOG_LINE`, repository-only polling | More reliable and easier to test |
| D3 | Keep a Paper-only log buffer capped at 20 lines | Unlimited log list, reuse global log panel | Prevents UI bloat and keeps focus high |
| D4 | Show API status as `IDLE / RUNNING / OK / ERROR` | `UP / DOWN`, latency-heavy card | Matches user request and is sufficient operationally |
| D5 | Show both `Latest Signals` table and current signal detail | Only current signal, only history table | Gives both fast scanability and detailed reasoning |
| D6 | Treat engine state as explicit status event, not inferred from session text | Infer from `paper_mode` or tab visibility | Removes ambiguity and supports `STOPPED` even when UI is open |

---

## Proposed UI Layout

The `PAPER` tab becomes a vertical dashboard with five sections:

1. Header row
   - `Paper Engine: RUNNING / STOPPED`
   - `Session Info`
   - `API Status` compact badges: `Grok`, `Gemini`

2. Signal detail card
   - Current market id
   - Current phase: `SCANNING`, `ENRICHING`, `DECIDING`, `EXECUTED`, `SKIPPED`
   - `confidence_score`, `agreement_ratio`, `source_quality`
   - `decision`
   - `reasons` as a wrapped multiline text block

3. `Latest Signals` table
   - Columns: `Time`, `Market`, `Action`, `Confidence`, `Agreement`, `Source Q`, `Profile`, `Reason Summary`
   - Keep the latest 20 rows

4. `Paper Logs` panel
   - Multiline read-only text or compact table
   - Shows only Paper-relevant logs, capped at 20 lines

5. Existing Paper tables
   - Session / open positions / closed positions / replay remain, but moved lower in the tab

---

## Event Model

### 1. `PAPER_STATUS`

Purpose: drive engine state and high-level phase.

Payload shape:

```python
{
    "engine_state": "RUNNING" | "STOPPED",
    "paper_mode": bool,
    "scan_state": "IDLE" | "SCANNING" | "ENRICHING" | "DECIDING" | "EXECUTING",
    "last_updated_at": "ISO-8601 timestamp",
}
```

Primary publishers:
- `src/gui/__main__.py` on startup/shutdown
- `src/paper_trading/resolver.py` on loop start/loop stop/cycle begin/cycle end
- Possibly execution or enrichment hooks when entering phase transitions

### 2. `PAPER_API_STATUS`

Purpose: drive `Grok` and `Gemini` badges.

Payload shape:

```python
{
    "api": "grok" | "gemini",
    "status": "IDLE" | "RUNNING" | "OK" | "ERROR",
    "message": str | None,
    "market_id": str | None,
    "updated_at": "ISO-8601 timestamp",
}
```

Primary publishers:
- `src/enrichment/worker.py`
- `src/enrichment/enrichment_service.py`
- `src/enrichment/signal_extractor.py` for Gemini fallback

### 3. `PAPER_SIGNAL_EVENT`

Purpose: feed current detail card and latest-signals table.

Payload shape:

```python
{
    "market_id": str,
    "phase": "SCANNING" | "ENRICHED" | "DECIDED" | "EXECUTED" | "SKIPPED",
    "action": "ENTER" | "SKIP" | "EXIT" | None,
    "confidence_score": float | None,
    "agreement_ratio": float | None,
    "source_quality": float | None,
    "profile": str | None,
    "reasons": list[str],
    "summary": str,
    "timestamp": "ISO-8601 timestamp",
}
```

Primary publishers:
- Candidate scan point in GUI or worker loop
- Enrichment completion
- Decision engine output
- Paper execution or resolver result

### 4. `PAPER_LOG_LINE`

Purpose: populate the Paper-only log panel directly.

Payload shape:

```python
{
    "level": "debug" | "info" | "warning" | "error",
    "message": str,
    "scope": "paper",
    "timestamp": "ISO-8601 timestamp",
    "market_id": str | None,
}
```

Notes:
- The `PAPER` tab should subscribe to `PAPER_LOG_LINE`.
- Optionally, it may also observe `LOG_LINE` and `LogCapture` data when `scope == "paper"` or when event data contains `paper_mode=True`.
- New code should prefer publishing `PAPER_LOG_LINE` directly.

---

## Data Flow

### Engine state

```text
App startup
  -> create bus
  -> create PaperRepository / PaperSessionManager / PaperMarketResolver
  -> publish PAPER_STATUS(engine_state="RUNNING" if resolver thread starts else "STOPPED")

App shutdown
  -> resolver.stop()
  -> publish PAPER_STATUS(engine_state="STOPPED")
```

### Signal scanning and reasoning

```text
scan cycle begins
  -> publish PAPER_STATUS(scan_state="SCANNING")
  -> publish PAPER_LOG_LINE("scan cycle started")

candidate inspected
  -> publish PAPER_SIGNAL_EVENT(phase="SCANNING", market_id=..., summary="candidate detected")

grok call starts
  -> publish PAPER_API_STATUS(api="grok", status="RUNNING")

grok succeeds/fails
  -> publish PAPER_API_STATUS(api="grok", status="OK" | "ERROR")

gemini fallback starts if needed
  -> publish PAPER_API_STATUS(api="gemini", status="RUNNING")

decision produced
  -> publish PAPER_SIGNAL_EVENT(
       phase="DECIDED",
       action=decision.action,
       confidence_score=...,
       agreement_ratio=...,
       source_quality=...,
       reasons=decision.reasons,
       summary="ENTER ... / SKIP ..."
     )
  -> publish PAPER_LOG_LINE("decision: ...")
```

### GUI rendering

```text
PAPER tab subscribes to:
  PAPER_STATUS
  PAPER_API_STATUS
  PAPER_SIGNAL_EVENT
  PAPER_LOG_LINE
  PAPER_DATA_UPDATED
  PAPER_RESOLVED

Each event updates a bounded local state:
  engine badge
  api badges
  current signal detail
  latest signals rows (max 20)
  paper logs (max 20)
```

---

## Required Code Changes

### `src/gui/panels/paper.py`

- Add UI sections for:
  - engine status
  - API badges
  - current signal detail
  - latest signals table
  - Paper logs panel
- Maintain bounded in-memory state:
  - `self._paper_logs`
  - `self._latest_signals`
  - `self._current_signal`
  - `self._api_status`
  - `self._engine_state`
- Subscribe to the new Paper event types
- Keep existing session / open / closed / replay rendering intact

### `src/gui/poller.py`

- Publish periodic `PAPER_STATUS` snapshots while `paper_mode` is on
- If a scan loop is represented here, emit scan-state transitions
- If poller becomes the central place to bridge captured logs into Paper, emit `PAPER_LOG_LINE` for matching events

### `src/gui/models/log_capture.py`

- No schema change required unless extra metadata normalization is needed
- Optional small enhancement: preserve timestamp if not already present

### `src/paper_trading/resolver.py`

- Publish `PAPER_STATUS` transitions for cycle start/end
- Publish `PAPER_LOG_LINE` for key actions:
  - cycle start
  - no open positions
  - snapshot updated
  - position resolved

### `src/pipeline/decision_engine.py`

- Preserve `reasons` as-is
- Add a lightweight publish hook or return-path integration so the GUI receives `PAPER_SIGNAL_EVENT` for `ENTER` and `SKIP`

### `src/enrichment/worker.py` and enrichment service/client boundaries

- Publish `PAPER_API_STATUS` transitions for Grok and Gemini
- Publish `PAPER_SIGNAL_EVENT` after successful enrichment with confidence fields
- Publish `PAPER_LOG_LINE` messages for scan progress

### `src/gui/__main__.py`

- Emit initial engine state and wire any new collaborators required by the `PAPER` tab

---

## Testing Strategy

### Unit tests

- `tests/gui/test_paper_panel.py` or extend existing GUI tests:
  - `PAPER_STATUS` updates engine badge correctly
  - `PAPER_API_STATUS` updates Grok/Gemini badges
  - `PAPER_SIGNAL_EVENT` updates current detail and latest-signals table
  - `PAPER_LOG_LINE` maintains max 20 lines

- `tests/gui/test_poller.py`
  - poller emits Paper status events correctly

- `tests/paper_trading/test_resolver.py`
  - resolver publishes status/log events

- `tests/pipeline/test_decision_engine.py`
  - reasons are preserved into Paper signal event integration

### Manual verification

- Enable `Paper Mode` in `CTRL`
- Open `PAPER`
- Confirm engine badge changes to `RUNNING`
- Trigger or simulate scan cycle
- Confirm terminal logs continue and the Paper log panel updates independently
- Confirm `Latest Signals` gets new rows with confidence and agreement values
- Confirm API badges move through `IDLE -> RUNNING -> OK/ERROR`

---

## Risks and Mitigations

| Risk | Impact | Mitigation |
|---|---|---|
| Publishing too many GUI events | Noisy UI, redraw churn | Bound history to 20 rows and update only on meaningful transitions |
| Mixing global log stream into Paper view incorrectly | Irrelevant Paper logs | Prefer explicit `PAPER_LOG_LINE` over text filtering |
| API status gets stuck in `RUNNING` on exception | Misleading operator state | Ensure error paths always publish terminal status |
| Event payload drift across publishers | Broken UI assumptions | Keep one canonical payload schema in code comments/tests |

---

## Implementation Order

1. Add the design file and align on event schemas
2. Extend `paper.py` UI with the new monitoring sections
3. Add event publishing in resolver, poller, and enrichment/decision boundaries
4. Add focused tests for Paper panel state updates and bounded history
5. Run targeted verification in GUI and unit tests
