# Live Trading Fixes - Agents Team

> Source plan: `docs/live-trading-fixes-plan.md`
> Mode: same-session execution with subagent dispatch
> Target: implement Task 1-10 with clear ownership, minimal merge conflict

## Team Objective

Implement full scope from `live-trading-fixes-plan.md` with:

- strict task ownership per agent
- parallel execution where dependencies allow
- mandatory 2-stage review after each implementation task

## Decision Log

- Decision: Use one orchestrator plus domain agents.
  - Why: keeps architecture decisions centralized while implementation runs in parallel.
- Decision: Use two review gates on every task (`spec compliance` then `code quality`).
  - Why: prevents both under-build and over-build during fast parallel execution.
- Decision: Split ownership by file domain to avoid edit collisions.
  - Why: most conflicts in this plan come from `control.py` and `runtime.py`.
- Decision: Keep manual live verification as a dedicated QA agent responsibility.
  - Why: live trading behavior cannot be fully validated by unit tests alone.

## Agent Roster

### 1) Orchestrator Agent

Role:

- Owns sequencing, dependency gates, merge order, and issue triage.

Responsibilities:

- dispatch task prompts to implementer agents
- enforce "spec review -> quality review -> done"
- block downstream tasks if upstream contract not met
- keep task status synced with plan checklist

Primary files:

- `docs/live-trading-fixes-plan.md`
- `docs/live-trading-fixes-agents-team.md`

### 2) Agent A - Config and UI Controls

Role:

- Implements GUI config and control surface for new live policy settings.

Assigned tasks:

- Task 1
- Task 2

Primary files:

- `src/gui/models/config_store.py`
- `src/gui/models/control_proxy.py`
- `src/config.py`
- `.env.example`
- `src/gui/panels/control.py`

### 3) Agent B - Live Exposure Data and Main Table

Role:

- Makes GUI main table reflect live open orders + open positions in one unified view.

Assigned tasks:

- Task 3
- Task 4
- Task 5

Primary files:

- `src/gui/models/live_exposure_view.py` (new)
- `src/gui/models/open_orders_fetcher.py`
- `src/gui/poller.py`
- `src/gui/__main__.py`
- `src/gui/panels/control.py`

### 4) Agent C - Market Window Policy

Role:

- Enforces short-horizon sports market selection in live runtime.

Assigned tasks:

- Task 6

Primary files:

- `src/ingestion/polymarket_client.py`
- `src/live_trading/runtime.py`

### 5) Agent D - Maker Execution Lifecycle

Role:

- Refactors quote/execution path for maker policy and cancel/repost lifecycle.

Assigned tasks:

- Task 7
- Task 8

Primary files:

- `src/execution/quote_resolver.py`
- `src/execution/trade_executor.py`
- `src/execution/maker_execution_manager.py` (new)
- `src/live_trading/runtime.py`
- `src/gui/models/open_orders_fetcher.py`

### 6) Agent E - QA and Live Verification

Role:

- Owns test coverage expansion and live-mode validation evidence.

Assigned tasks:

- Task 9
- Task 10

Primary files:

- `tests/gui/...`
- `tests/live_trading/...`
- `tests/execution/...`
- verification log artifact in `docs/` (new file produced by Agent E)

### 7) Agent R1 - Spec Compliance Reviewer

Role:

- Checks implementation vs task contract exactly.

Gate rule:

- Must approve before code-quality review starts.

### 8) Agent R2 - Code Quality Reviewer

Role:

- Checks maintainability, risk, regressions, missing tests.

Gate rule:

- Must approve before task can be marked done.

## File Ownership Map

- Agent A owns config/control state files. No other agent edits these without orchestrator approval.
- Agent B owns GUI live exposure wiring and table rendering.
- Agent C owns market filtering logic.
- Agent D owns execution policy and order lifecycle logic.
- Agent E owns tests and verification outputs.
- Shared hotspots:
  - `src/gui/panels/control.py` (Agent A + Agent B, serialized merge only)
  - `src/live_trading/runtime.py` (Agent C + Agent D, serialized merge only)

## Execution Waves

### Wave 0 - Setup

- Orchestrator creates task queue from Task 1-10.
- Orchestrator enforces branch/worktree naming and file ownership.

### Wave 1 - Foundations

- Agent A: Task 1
- Agent D: Task 7

Gate:

- Both tasks pass R1 and R2.

### Wave 2 - Parallel Build

- Agent A: Task 2 (depends on Task 1)
- Agent B: Task 3
- Agent C: Task 6 (uses config from Task 1)
- Agent D: Task 8 (depends on Task 7)

Gate:

- All four tasks pass R1 and R2.

### Wave 3 - Integration for GUI Main Table

- Agent B: Task 4 (depends Task 3 and config keys from Task 1/2)
- Agent B: Task 5 (depends Task 4)

Gate:

- Task 5 passes R1 and R2.

### Wave 4 - QA and Validation

- Agent E: Task 9
- Agent E: Task 10

Gate:

- Done criteria in plan fully satisfied.

## Review Protocol per Task

1. Implementer agent completes assigned task and runs local verification.
2. R1 checks strict spec compliance with file/line findings.
3. Implementer fixes R1 findings.
4. R2 performs code-quality review.
5. Implementer fixes R2 findings.
6. Orchestrator marks task done in `live-trading-fixes-plan.md`.

## Required Output from Each Implementer Agent

- short summary of what changed
- list of touched files
- verification commands run
- test results summary
- explicit residual risks (if any)

## Branch and Worktree Convention

- Branch prefix: `codex/`
- Suggested names:
  - `codex/livefix-agent-a-config-ui`
  - `codex/livefix-agent-b-live-exposure`
  - `codex/livefix-agent-c-market-window`
  - `codex/livefix-agent-d-maker-lifecycle`
  - `codex/livefix-agent-e-qa`

## Completion Criteria

Team is complete only when:

- all Task 1-10 are checked done in `docs/live-trading-fixes-plan.md`
- R1 and R2 approval exists for every implemented task
- Task 10 verification evidence exists and confirms all 3 user pain points are resolved
