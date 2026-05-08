# CLI Backend Logging Visual Design

Date: 2026-04-14
Status: Approved for implementation handoff
Scope: CLI backend log readability improvements (no business logic changes)

## 1. Understanding Summary

- Build goal: improve backend CLI log readability because current output is mostly white and hard to scan.
- Primary users: operator/developer monitoring runtime behavior in terminal.
- Chosen color model: level-based coloring (`DEBUG`, `INFO`, `WARNING`, `ERROR`, `CRITICAL`).
- Chosen stack: Rich logging.
- Chosen output format: `time | level | logger | message`.
- Chosen scope: prioritize app-internal (`src`) logs; third-party logs should not dominate visibility.
- Chosen non-TTY behavior: still output text with color when environment supports ANSI.
- Chosen operating profile: maximum visibility/readability, accepting higher overhead/risk than conservative defaults.

## 2. Assumptions

- `rich` can be installed and imported in runtime environment.
- Logging is initialized centrally via existing bootstrap path in [main.py](main.py) -> [src/gui/__main__.py](src/gui/__main__.py) -> [src/observability/logging_setup.py](src/observability/logging_setup.py).
- Existing module log calls (`logging.getLogger(...)`, `structlog.get_logger(...)`) remain unchanged.
- No GUI panel behavior is modified in this task; this is CLI backend presentation only.
- Logging configuration failure must never crash application startup.

## 3. Non-Functional Requirements

- Performance: low incremental overhead in hot runtime loops; avoid heavy per-record transformations.
- Scale: should remain readable under bursty logs (market scans, execution loops).
- Security/Privacy: no additional sensitive fields emitted by formatting changes.
- Reliability: logging setup failures must degrade gracefully to safe fallback.
- Maintainability: all behavior controlled from one logging bootstrap file.

## 4. Decision Log

### D1 - Level-based color semantics

- Decision: use explicit level coloring (debug gray, info green, warning yellow, error red, critical high-emphasis).
- Alternatives considered:
  - Module-based coloring only.
  - Minimal color on warning/error only.
- Why chosen: fastest cognitive triage for operational incidents.

### D2 - Readability-focused line structure

- Decision: standardize to `time | level | logger | message`.
- Alternatives considered:
  - `level | logger | message`.
  - `time | level | message`.
- Why chosen: preserves chronology and source attribution while staying scannable.

### D3 - Rich as rendering backend

- Decision: use RichHandler-based rendering for CLI output.
- Alternatives considered:
  - ANSI-only manual formatter.
  - Keep current mixed structlog/std-logging style.
- Why chosen: better Windows behavior, stronger formatting control, cleaner maintainability.

### D4 - Scope prioritization

- Decision: optimize visual emphasis for app logs (`src`); de-emphasize third-party noise.
- Alternatives considered:
  - Style all logs equally.
  - Silence third-party logs aggressively.
- Why chosen: keeps observability without sacrificing focus.

### D5 - No runtime toggle feature

- Decision: no `LOG_COLOR` env switch in this iteration.
- Alternatives considered:
  - Add `LOG_COLOR=auto|on|off`.
  - Prod-only toggle.
- Why chosen: user requested always-on behavior for this design iteration.

### D6 - Maximum visibility operating profile

- Decision: optimize for readability over strict minimal overhead.
- Alternatives considered:
  - Conservative production profile.
  - Balanced profile.
- Why chosen: direct user preference.

## 5. Final Design

### 5.1 Architecture

- Keep [src/observability/logging_setup.py](src/observability/logging_setup.py) as the single source of truth for logging presentation.
- Configure one unified console pipeline so both std logging and structlog records render in the same visual grammar.
- Install Rich-based console handler as primary human-facing renderer.

### 5.2 Data Flow

1. Application startup calls `configure_logging()`.
2. Bootstrap computes log level and environment rendering mode.
3. Root handlers are configured with Rich console rendering.
4. Module log events from `logging` and `structlog` flow through centralized processors/formatters.
5. Terminal displays unified colored lines: `time | level | logger | message`.

### 5.3 Error Handling & Fallback

- If Rich initialization/import fails:
  - fallback to safe standard formatter,
  - preserve same field order as much as possible,
  - never interrupt application startup.
- If handler configuration fails unexpectedly:
  - reset to minimal root handler,
  - continue service execution.

### 5.4 Edge Cases

- Bursty logs: avoid expensive per-record formatting logic.
- Mixed sources: normalize both structured and standard records into one line schema.
- Third-party verbosity: keep visible but controlled via logger-level policy.
- ANSI/non-TTY: still emit colored text when supported; keep readability if color is unavailable.

### 5.5 Validation Plan

- Unit-level checks for logging bootstrap behavior:
  - Rich-enabled path,
  - fallback path,
  - line layout conformance.
- Integration smoke:
  - run app entrypoint,
  - verify no startup regression,
  - verify level-color output across representative app modules.
- Operational check:
  - ensure `WARNING`/`ERROR` are immediately distinguishable under runtime load.

## 6. Explicit Non-Goals

- No refactor of business modules to change log call sites.
- No UI log panel redesign in this task.
- No new feature flags/toggles for logging behavior.
- No expansion into centralized log shipping/aggregation.

## 7. Risks Acknowledged

- Slight runtime overhead due to richer console rendering.
- Color rendering differences across shells/terminal emulators on Windows.
- Mixed logger ecosystems may expose minor formatting inconsistencies that require iterative tuning.

## 8. Implementation Handoff Criteria

Implementation can start when:

- logging bootstrap changes are isolated to observability setup,
- fallback safety path is included,
- validation checklist above is executed.
