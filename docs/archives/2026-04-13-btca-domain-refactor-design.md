# BTCA Panel Domain Refactor Design

Date: 2026-04-13
Scope: BTCA panel structure refactor for maintainability and size reduction
Target file: src/gui/panels/btc_auto.py

## 1) Understanding Summary

- Continue refactoring BTCA panel into clear domains: UI layout, runtime orchestration, config and state mapper.
- Reduce main panel file size quickly from current large size to approximately 500-700 lines.
- Preserve 100 percent compatibility for existing BTCAutoPanel API, including method and field names.
- Maintain runtime performance parity, with no accepted performance regression.
- Scale target for this refactor remains single panel and single session, up to around 50 candidate markets per tick.
- Security scope remains unchanged in this phase, with no additional security expansion requested.
- Reliability should be improved with lightweight runtime guardrails while preserving current business behavior.
- Team maintainability target is a team-scale structure with explicit module contracts and domain-based review discipline.

## 2) Assumptions

- Refactor is structural only, not feature expansion.
- Trading business logic and external behavior remain unchanged.
- Existing event payload shapes must remain stable for integration compatibility.
- Existing tests are baseline safety net and must continue to pass.
- New tests may be added only to lock current behavior and guard refactor boundaries.

## 3) Non-Goals

- No public API redesign for BTCAutoPanel.
- No schema migration for runtime state or storage payloads.
- No broad security redesign in this iteration.
- No behavior changes in signal generation, order flow, or settlement semantics.

## 4) Selected Design Approach

Selected: Hybrid Mixin plus Domain Services (Approach 2)

Why selected:

- Meets strict backward compatibility constraints.
- Enables aggressive file-size reduction in main panel.
- Provides clear domain boundaries suitable for team ownership.
- Allows incremental migration with controlled risk.

Alternatives considered:

- Pure mixin split only: fast but weaker contracts for larger-team maintenance.
- Utility function extraction only: lowest design clarity and weaker ownership boundaries.

## 5) Domain Architecture

### 5.1 Facade Layer

- File: src/gui/panels/btc_auto.py
- Role: compatibility facade and composition root.
- Keeps all existing method and field names.
- Delegates heavy logic to domain modules.

### 5.2 UI Layout Domain

- New module: src/gui/panels/btc_auto_ui_mixin.py
- Responsibilities:
  - Build DearPyGui tree and sections.
  - Bind themes and visual states.
  - Render and sync UI text and colors from state snapshots.
- Excludes business and orchestration logic.

### 5.3 Runtime Orchestration Domain

- New module: src/gui/panels/btc_auto_runtime_mixin.py
- Responsibilities:
  - Worker lifecycle and tick loop.
  - Reconcile unresolved positions.
  - Runtime event emission and handling.
- Guardrails:
  - Bounded backoff policy for repeated tick failures.
  - Error isolation to avoid cross-domain cascade failures.

### 5.4 Config and State Mapper Domain

- New module: src/gui/panels/btc_auto_state_mapper.py
- Responsibilities:
  - Load and save config mapping.
  - UI-to-config collection and normalization.
  - Position and payload mapping helpers.
  - ISO parsing and display formatting helpers.
- Prefer pure functions for direct unit testing.

## 6) Migration Plan (Order of Execution)

1. Mapper first (low risk):
   - Move mapping and parsing helpers out of main panel.
   - Keep facade wrappers with old method names.
2. Runtime second (highest impact):
   - Move worker, tick, unresolved reconcile, runtime events.
   - Add lightweight bounded backoff and branch-level error isolation.
3. UI third:
   - Move build and UI sync rendering methods.
   - Preserve callback wiring signatures and item tags.
4. Cleanup:
   - Remove dead code and duplicate helpers.
   - Verify final line-count target in facade file.

## 7) Compatibility Contract

- BTCAutoPanel external API remains unchanged.
- Existing test monkeypatch paths remain valid.
- Event bus topic names and payload field names remain unchanged.
- Existing button and widget tags remain unchanged.

## 8) Reliability and Performance Constraints

- No accepted performance regression.
- Single panel and single session target with up to around 50 candidates per tick.
- Runtime guardrails are additive and must not alter trading decisions.

## 9) Risk Register and Mitigation

- Risk: monkeypatch breakage after moving methods.
  - Mitigation: keep facade methods as compatibility wrappers.
- Risk: event payload drift.
  - Mitigation: lock existing payload shapes and add regression checks.
- Risk: duplicated subscription binding in split modules.
  - Mitigation: preserve and centralize bind flags and one-time binding checks.
- Risk: hidden behavior changes in unresolved reconciliation.
  - Mitigation: add focused regression tests around deferred settlement flow.

## 10) Testing Strategy

- Keep full regression on existing panel tests.
- Add mapper unit tests for parsing and mapping functions.
- Add runtime tests with fake bus and fake executor for:
  - tick success and skip paths,
  - repeated error handling with bounded backoff,
  - stop-reason propagation,
  - unresolved queue reconciliation behavior.
- Add contract checks that facade method names and key side effects remain intact.

## 11) Definition of Done

- Main facade file reduced to approximately 500-700 lines.
- New domain modules exist with clear ownership boundaries.
- Existing panel tests pass.
- New domain-level tests pass.
- No diagnostics introduced in changed files.
- Runtime behavior validated as equivalent under existing scenarios.

## 12) Decision Log

1. Decision: Choose domain-driven split over mechanical line split.
   - Alternatives: pure mixin only, utility extraction only.
   - Reason: domain contracts and team-scale maintainability.

2. Decision: Keep full BTCAutoPanel API compatibility.
   - Alternatives: private method renames or public API changes.
   - Reason: preserve current tests and integration safety.

3. Decision: Add lightweight runtime guardrails.
   - Alternatives: keep orchestration unchanged.
   - Reason: improve reliability without business-logic drift.

4. Decision: Keep security scope unchanged for this phase.
   - Alternatives: introduce log redaction framework now.
   - Reason: maintain focused scope and delivery speed.

5. Decision: Prioritize size reduction target in facade file.
   - Alternatives: slower incremental extraction.
   - Reason: immediate maintainability impact while preserving behavior.

## 13) Implementation Delta Review (2026-04-13)

- Design intent remains valid; no architecture-level deviation was required during implementation.
- Runtime guardrail verification and tick-flow parity evidence are recorded in:
  - `reports/2026-04-13-btca-tickflow-before-after.md`
  - `reports/2026-04-13-btca-runtime-guardrail-verification.md`
- Team handoff artifacts are recorded in:
  - `docs/2026-04-13-btca-domain-refactor-changelog.md`
  - `docs/2026-04-13-btca-domain-refactor-review-checklist.md`
