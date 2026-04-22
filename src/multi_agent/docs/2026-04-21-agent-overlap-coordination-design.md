# Agent Overlap Coordination - Design

Date: 2026-04-21
Last updated: 2026-04-22
Status: Implemented - hard overlap enabled by default
Scope: Ensure overlapping market scan coverage across enabled agents before consensus

---

## 1. Understanding Lock

- Goal: ensure enabled agents have a guaranteed overlapping scan region so `EnsembleVoter` can produce consensus reliably.
- Current issue: each provider scans different slices (global top-N, BTC-only, whale-activity only), so overlap is incidental, not guaranteed.
- In-scope:
  - `news_reader`, `whale_hunter`, `sniper`, `copycat`, `arbitrage`
  - `reader` participates through `evaluate_market()` when a context provider is wired
  - overlap gating for consensus eligibility
- Out-of-scope:
  - execution gateway implementation
  - changing domain strategy logic of each agent
  - replacing Gemini decision logic inside agents

---

## 2. Current Failure Pattern

Consensus is evaluated per `market_id`. If agents scan disjoint markets, consensus rarely triggers even when individual agents are healthy.

Observed scan behavior (original — trước redesign):

- `NewsMarketProvider`: global active markets, ranked top-N
- `SniperSignalProvider`: ~~BTC keyword only~~ → **domain-agnostic sau redesign** (xem `2026-04-21-sniper-domain-agnostic-redesign.md`)
- `WhaleDataProvider`: markets with recent whale trades only

Result: overlap is opportunistic and unstable.

---

## 3. Proposed Mechanism

### 3.1 New Components

1. `OverlapCoordinator` (new runtime component)

- owns shared focus-market set for current window
- collects candidates from enabled providers
- enforces per-agent focus quota

1. `CoverageTracker` (new runtime component)

- tracks which agents evaluated which focus market in rolling window
- feeds overlap eligibility signal to `EnsembleVoter`

1. `FocusAwareProvider` contract (extension)

- providers expose candidate lists, not only final signals
- providers can prioritize coordinator focus markets

### 3.2 New Data Models

```python
@dataclass(slots=True)
class MarketCandidate:
    market_id: str
    source_agent: str
    base_score: float
    yes_price: float | None
    tags: frozenset[str] = frozenset()
    discovered_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))


@dataclass(slots=True)
class FocusMarket:
    market_id: str
    aggregate_score: float
    contributing_agents: set[str]
    domain_pool: str
    selected_at: datetime


@dataclass(slots=True)
class AgentMarketCoverage:
    market_id: str
    agent_name: str
    evaluated_at: datetime
    verdict: Literal["SIGNAL", "SKIP", "ERROR"]
```

### 3.3 Coordinator Algorithm

At each refresh interval:

1. Pull candidate lists from each enabled focus-aware provider (providers implementing `FocusAwareProvider` only; others are skipped).
2. Merge by `market_id`.
3. Compute aggregate score:

- weighted source vote (`source_weight[agent]`)
- diversity bonus for markets seen by multiple agents
- freshness bonus (recently discovered)

4. Build per-domain focus pools (crypto, macro/politics, others).
5. Select focus markets with minimum overlap constraint:

- each selected market must have at least `min_candidate_sources` contributing agents.
- `focus_size=0` means select the full eligible merged candidate universe.
- `focus_size>0` means select only the top N markets.

6. Publish the focus set to a shared in-memory snapshot (thread-safe, protected by `asyncio.Lock`).

**Timing note:** The coordinator refresh cycle (`focus_refresh_seconds`) is independent of each agent's `interval`. Agents read the current focus snapshot at the start of their own `evaluate()` call — there is no synchronization between the two timers. This means an agent may evaluate with a focus set that is up to `focus_refresh_seconds` seconds stale. This is acceptable: the focus set is advisory, not a hard constraint. Agents that miss a refresh window simply use the previous snapshot until the next one is available.

---

## 4. Agent Evaluation Contract

### 4.1 Extended Agent API (backward-compatible)

```python
class BaseAgent:
    async def evaluate(self) -> AgentSignal | None: ...

    async def evaluate_market(
        self,
        market_id: str,
        *,
        context: dict[str, Any],
    ) -> AgentSignal | None:
        # Default returns None — NOT forwarded to evaluate().
        # Forwarding would cause false coverage: CoverageTracker would record
        # the agent as having evaluated market_id when it never looked at it.
        # Agents MUST override this method to participate in overlap coordination.
        return None
```

**Migration note:** Agents that do not override `evaluate_market()` are treated as "overlap-unaware" — they still contribute signals via `evaluate()` as before, but their signals do NOT count toward `min_coverage_agents` in the overlap gate. This is intentional: only agents that explicitly evaluated the same market contribute to overlap consensus.

### 4.2 FocusAwareProvider Protocol

Providers that want to participate in coordinator candidate collection MUST expose `get_candidates()` separately from `__call__()`.

```python
from typing import Protocol, runtime_checkable

@runtime_checkable
class FocusAwareProvider(Protocol):
    async def get_candidates(self) -> list[MarketCandidate]:
        """Return all market candidates without applying final signal filter.

        Contrast with __call__() which returns the final signal (one item or
        filtered list). get_candidates() returns the full eligible pool so the
        coordinator can build an aggregate focus set.
        """
        ...

    async def __call__(self) -> ...:
        """Existing signal output — unchanged."""
        ...
```

**Implementation rule:** providers that implement `FocusAwareProvider` use `get_candidates()` internally inside `__call__()` rather than duplicating fetch logic. Example:

```python
class SniperSignalProvider:
    async def get_candidates(self) -> list[MarketCandidate]:
        markets = await self._gamma.fetch_markets(active_only=True)
        return [
            MarketCandidate(
                market_id=m.market_id,
                source_agent="sniper",
                base_score=abs(m.yes_price - 0.5),
                yes_price=m.yes_price,
                tags=self._extract_tags(m),  # extracts all words from question + market.tags
            )
            for m in markets if self._passes_filter(m)
        ]

    async def __call__(self) -> dict[str, Any] | None:
        candidates = await self.get_candidates()
        if not candidates:
            return None
        best = max(candidates, key=lambda c: c.base_score)
        return self._to_signal(best)  # resolve MarketCandidate → signal dict
```

Providers that do NOT implement `FocusAwareProvider` are skipped by the coordinator's candidate collection. The coordinator degrades gracefully: fewer candidate sources → smaller focus pool, but no crash.

### 4.3 Orchestrator Scheduling Rule

For each enabled agent on each cycle:

- agent must process `per_agent_focus_quota` markets from current focus set, or all focus markets when `per_agent_focus_quota=0`
- if `fallback_allow_uncoordinated=false`, agent does not run its normal `evaluate()` path while overlap is active
- agents that do not override `evaluate_market()` are not counted as coverage

This guarantees overlapping scan attempts even with domain-specialized agents.

---

## 5. Consensus Gate Update

Add hard overlap gate before existing YES/NO vote threshold:

```python
if overlap.enabled and require_overlap_for_consensus:
    required = min_coverage_agents or health_monitor.healthy_count
    if coverage_tracker.covered_agents(market_id, within=coverage_window) < required:
        return None
```

Then existing consensus logic remains unchanged:

- direction grouping YES/NO
- threshold `max(min_consensus, int(healthy_count * 0.5))`

Meaning:

- overlap gate ensures agents looked at same market
- vote gate ensures enough aligned signals

---

## 6. Config Additions

```yaml
multi_agent:
  overlap:
    enabled: true
    focus_refresh_seconds: 30
    focus_size: 0              # 0 = all eligible candidates, >0 = top-N cap
    per_agent_focus_quota: 0   # 0 = every enabled agent evaluates every focus market
    min_candidate_sources: 1  # start at 1; raise to 2 after empirical validation
    min_coverage_agents: 0    # 0 = all healthy agents
    coverage_window_seconds: 180
    require_overlap_for_consensus: true
    fallback_allow_uncoordinated: false
    source_weights:
      news_reader: 1.0
      sniper: 1.0
      whale_hunter: 1.2
      copycat: 1.1
      arbitrage: 1.0
    domain_pools:
      crypto:
        keywords: ["btc", "bitcoin", "eth", "ethereum", "crypto"]
        agent_allowlist: ["news_reader", "sniper", "whale_hunter", "copycat", "arbitrage"]
      macro_politics:
        keywords: ["election", "president", "congress", "fed", "inflation", "war"]
        agent_allowlist: ["news_reader", "whale_hunter", "copycat", "arbitrage"]
```

---

## 7. Rollout Plan

Phase 0 (simple fix — try first):

Before implementing `OverlapCoordinator`, try this minimal change:

- Change `SniperSignalProvider.__call__()` to return `list[dict] | None` (all qualifying markets, not just best one)
- Update `SniperAgent.evaluate()` to iterate the list and emit one signal per market per cycle
- Observe overlap ratio in logs over 24–48h

**Exit criterion:** if `news_reader` + `sniper` + `whale_hunter` produce signals on the same `market_id` ≥ 30% of consensus windows → coordinator is not needed. Proceed to Phase 1 only if overlap remains insufficient.

Phase 1 (soft mode):

- enable coordinator + coverage metrics
- keep `require_overlap_for_consensus=false`
- observe overlap ratio and false-negative consensus drop

Phase 2 (hard mode):

- set `require_overlap_for_consensus=true`
- enforce `per_agent_focus_quota`

Phase 3 (full):

- integrate `copycat` and `arbitrage` providers into overlap pools

---

## 8. Metrics & Alerts

Required metrics:

- `overlap_focus_size`
- `overlap_market_coverage_ratio` (covered markets / focus markets)
- `overlap_agent_quota_satisfaction_ratio`
- `consensus_blocked_by_overlap_count`
- `consensus_reached_count`

Alerts:

- warning if quota satisfaction < 70% for 5 consecutive windows
- critical if overlap coverage is 0 for > 10 minutes while agents are healthy

---

## 9. Structured Review (Skill Workflow)

### 9.1 Skeptic / Challenger Findings

Objection S1: "Coordinator can become a single point of failure."

- Resolution: fallback behavior with last-known focus snapshot and TTL.

Objection S2: "Forcing quota may degrade agent quality."

- Resolution: staged rollout (soft then hard), plus per-agent quota tuning.

Objection S3: "Domain-specialized agents may still skip many focus markets."

- Resolution: domain pools + allowlist to avoid impossible assignments.

### 9.2 Constraint Guardian Findings

Objection C1: "Extra API calls may increase latency/cost."

- Resolution: one shared candidate collection cycle per refresh window, reused by all agents.

Objection C2: "State complexity may hurt reliability."

- Resolution: keep coordinator state in-memory with explicit expiry and simple dataclasses.

Objection C3: "Need operational observability."

- Resolution: mandatory overlap metrics and alert rules defined in Section 8.

### 9.3 User Advocate Findings

Objection U1: "Operators need to understand why consensus did not fire."

- Resolution: add explicit reason `blocked_by_overlap` in ensemble logs/telemetry.

Objection U2: "Config burden may become too high."

- Resolution: provide safe defaults; only tune `focus_size`, `quota`, `min_coverage` first.

### 9.4 Integrator / Arbiter Decision

- Accepted objections: S1, S3, C3, U1, U2
- Partially accepted: S2, C2 (guarded by staged rollout)
- Rejected objections: none

Final disposition: APPROVED
Rationale: design is implementable incrementally, preserves existing agent logic, and adds deterministic overlap guarantees required for stable consensus.

---

## 10. Decision Log

| # | Decision | Alternatives | Objections | Resolution |
|---|---|---|---|---|
| 1 | Add shared `OverlapCoordinator` | leave providers independent | SPOF risk | add last-known snapshot fallback |
| 2 | Add coverage gate before consensus | only keep vote threshold | may reduce trades | staged rollout + tunable gate |
| 3 | Add per-agent focus quota | best-effort overlap only | quality regression risk | low default quota + monitoring |
| 4 | Use domain pools + allowlist | global focus for all agents | impossible assignments | scoped pools by domain |
| 5 | Keep backward-compatible `evaluate()` | hard switch to new API | migration cost | optional `evaluate_market()` extension |
| 6 | Enable hard overlap only in phase 2 | hard enable immediately | behavior shock | soft mode first |
| 7 | `evaluate_market()` default returns `None` | forward to `evaluate()` | false coverage: agent recorded as evaluating market it never saw | returning None correctly marks agent as overlap-unaware |
| 8 | Define `FocusAwareProvider` as explicit Protocol | implicit duck typing | coordinator silently skips providers that lack `get_candidates()`, no type safety | runtime_checkable Protocol enables `isinstance()` check + clear contract |
| 9 | `min_candidate_sources` default = 1 | default = 2 | with 3 agents scanning different domains, `min_candidate_sources=2` produces empty focus pools in practice | start at 1; raise after empirical data confirms sufficient overlap |
| 10 | Add Phase 0 (expand SniperSignalProvider scan) before coordinator | jump to coordinator | coordinator adds 2 new components; if scan expansion alone fixes overlap, complexity is wasted | measure first, build only if needed |
