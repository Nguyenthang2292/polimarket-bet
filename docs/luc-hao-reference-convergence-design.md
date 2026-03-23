# Luc Hao Reference Convergence Design

## Understanding Summary

- Scope covers all 26 files under `src/iching/knowledge/luc-hao/reference`.
- Goal is to converge the entire reference set to the newer template already used by files `13-25`.
- The audit must verify both document structure and cross-file hook quality.
- Hook quality includes outbound links, ownership delegation, and inbound dependency sanity.
- The system should end with one shared template, one shared hook contract, and no legacy-format files.
- Non-goal: re-litigating domain correctness of every Luc Hao rule; this design is for document-system convergence.

## Assumptions

- The newer template used by files `13-25` is the canonical target format.
- Hooks should be machine-readable and should not mix prose notes with file dependencies.
- Some sections may remain topic-specific, but all files must share the same document architecture.
- Hub files such as `07-dung-than.md`, `14-nhat-than.md`, and `17-sinh-khac-hao-dong-tinh.md` should be treated as expected dependency anchors.

## Decision Log

- Decision: Use the newer `13-25` document pattern as the canonical template.
  - Alternatives considered: preserve both generations of templates; create a third hybrid format.
  - Why chosen: lowest migration ambiguity and already proven in the repository.
- Decision: Separate structure audit from hook audit.
  - Alternatives considered: one combined auditor.
  - Why chosen: structure drift and dependency drift are different failure modes.
- Decision: Add a dedicated normalization role.
  - Alternatives considered: fold normalization into structure audit.
  - Why chosen: naming, glossary, and machine-readable semantics need their own pass.
- Decision: Run convergence in batches rather than file-by-file opportunistically.
  - Alternatives considered: ad hoc fixes as issues are found.
  - Why chosen: preserves consistency and reduces partial migrations.

## Recommended Agent Team

### 1. Chief Architect

Owns the canonical convergence contract for the whole reference system.

Responsibilities:
- define the target template
- define mandatory vs optional sections
- define the hook contract
- define hub files and ownership expectations

### 2. Structure Auditor

Checks whether each file conforms to the canonical document architecture.

Responsibilities:
- verify section presence
- verify YAML block conventions
- verify schema declarations
- verify principles and data-section consistency

### 3. Hook Graph Auditor

Checks whether files link to each other in a coherent way.

Responsibilities:
- audit `should_link_with`
- audit `source_boundary.owns`
- audit `source_boundary.delegates_to`
- audit inbound and outbound dependency sanity

### 4. Normalization Auditor

Checks whether the whole set uses a shared document language.

Responsibilities:
- align section naming
- align field naming
- align glossary policy
- ensure hooks are path-only and prose stays outside hook lists

### 5. Report Synthesizer

Produces the convergence outputs needed for migration.

Responsibilities:
- structure matrix
- hook graph review
- migration plan by batch
- severity summary

## Canonical Template

All files should converge to this architecture:

1. `## Metadata`
2. `## Retrieval Notes`
3. `## Source Boundary`
4. `## Schema`
5. one or more core data sections
6. `## Case Patterns` when applicable
7. `## Principles`
8. `## Glossary` or an explicit system-wide decision to omit glossary everywhere

Topic-specific data sections may vary, but the architectural layers should be shared across all 26 files.

## Canonical Hook Contract

### `should_link_with`

- contains only file paths
- lists documents that should be read together for correct interpretation
- must not contain caution prose or retrieval comments

### `source_boundary.owns`

- defines what logic the file owns directly
- should be concise and machine-readable

### `source_boundary.delegates_to`

- lists logic that belongs in other files
- should point to exact files and, when useful, exact subdomains

### Inbound Expectations

- hub files should receive references from dependent files
- dependent files should not appear isolated when they rely on shared logic

## Audit Rubric

### Structure Pass Criteria

A file passes structure when it has:
- `Metadata`
- `Schema`
- `Principles`
- `Retrieval Notes`
- `Source Boundary`
- at least one core data section

Severity:
- `P0`: missing major template layer
- `P1`: template exists but ownership or retrieval framing is incomplete
- `P2`: naming or formatting drift without major retrieval risk

### Hook Pass Criteria

A file passes hook review when:
- dependencies are declared in `should_link_with`
- borrowed logic is declared in `delegates_to`
- path-only hook formatting is respected
- no critical file is logically isolated

Severity:
- `P0`: missing critical dependency declaration
- `P1`: hook exists but is incomplete or mis-layered
- `P2`: hook graph is usable but not well normalized

## Current Findings

- Files `00-12` are still on the older template generation.
- Files `13-25` are substantially closer to the target standard.
- Hook topology already exists in the newer group, but some files still mix prose notes with path dependencies.
- Several foundational files have strong inbound importance but weak or absent outbound declarations in the older generation.

## Execution Flow

1. Chief Architect publishes the canonical template spec.
2. Structure Auditor scans all 26 files.
3. Hook Graph Auditor builds the dependency graph.
4. Normalization Auditor resolves naming and semantic format drift.
5. Report Synthesizer produces migration artifacts.

## Deliverables

- `template-spec.md`
- `structure-audit.csv`
- `hook-graph.md`
- `migration-plan.md`

## Batch Plan

### Batch A

Migrate files `00-12` to the canonical template.

### Batch B

Normalize hook declarations across all 26 files.

### Batch C

Resolve remaining naming, schema, and glossary inconsistencies.
