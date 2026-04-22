# Agent Overlap Coordination - Implementation To-Do

Nguon yeu cau: src/multi_agent/docs/2026-04-21-agent-overlap-coordination-design.md
Ngay tao: 2026-04-21
Pham vi: overlap coordinator + coverage gate + docs/config updates
Cap nhat 2026-04-22: hard overlap da bat mac dinh, full focus semantics da them (`0 = all`), va `copycat`/`arbitrage` da tham gia overlap pool.

---

## Definition of Done

- [x] Phase 0 duoc do luong (hoac duoc bo qua co ly do ro rang)
  - Bo qua do luong 24-48h trong workspace local vi khong co runtime observation window; da chuyen sang implement full Phase 1-3.
- [x] Co `OverlapCoordinator` va `CoverageTracker` trong `src/multi_agent/`
- [x] Co `FocusAwareProvider` Protocol dinh nghia ro rang voi `get_candidates()`
- [x] Co config `multi_agent.overlap` parse duoc trong `MultiAgentConfig`
- [x] `AgentOrchestrator` co overlap refresh loop va pass focus context vao agents
- [x] `EnsembleVoter` co overlap gate truoc consensus vote gate
- [x] `News/Whale/Sniper` provider implement `FocusAwareProvider` (co `get_candidates()`)
- [x] `Copycat/Arbitrage` provider implement `FocusAwareProvider` (co `get_candidates()`)
- [x] `focus_size=0` chon toan bo candidate universe sau merge
- [x] `per_agent_focus_quota=0` bat moi enabled agent evaluate toan bo focus set
- [x] `min_coverage_agents=0` yeu cau tat ca healthy agents cover market truoc consensus
- [x] `evaluate_market()` default tra `None` (KHONG forward sang `evaluate()`)
- [x] Co metrics overlap + log reason khi consensus bi block boi overlap
- [x] Unit tests pass cho overlap algorithm, quota, gate

---

## Phase 0 - Simple Fix (Thu truoc, quyet dinh co can coordinator khong)

**Muc tieu:** Tang overlap tu nhien ma khong can them component moi.

- [x] `SniperSignalProvider.__call__()` -> doi tra `list[dict[str, Any]]` thay vi `dict | None`
  - Tra tat ca qualifying markets (khong chi best-1)
  - Giu nguyen `_passes_filter()` va `_compute_confidence()`
- [x] `SniperAgent.evaluate()` -> iterate list, emit mot `AgentSignal` cho market co confidence cao nhat trong cycle
  - Giu interface `AgentSignal | None` khong doi
- [x] Them log: so luong candidates pass filter moi cycle
- [ ] Observe logs 24-48h, do luong overlap ratio

**Exit criterion (bo qua Phase 1-3 neu dat):**

- [ ] `news_reader` + `sniper` + `whale_hunter` co signal cung `market_id` >= 30% consensus windows
  - Neu dat: coordinator khong can thiet, dong file todo nay
  - Neu khong dat: tiep tuc Phase 1

---

## Phase 1 - Soft Overlap Mode (chi chay neu Phase 0 khong du)

### 1a. Dinh nghia FocusAwareProvider Protocol

- [x] Tao `src/multi_agent/overlap_models.py`
  - `MarketCandidate` dataclass
  - `FocusMarket` dataclass
  - `AgentMarketCoverage` dataclass
- [x] Tao `src/multi_agent/focus_aware_provider.py`
  - `FocusAwareProvider` Protocol voi `get_candidates() -> list[MarketCandidate]`
  - `@runtime_checkable` de coordinator co the kiem tra `isinstance(provider, FocusAwareProvider)`
- [x] Update `src/multi_agent/providers/news_market_provider.py`
  - Implement `get_candidates()`: tra full scored pool (khong filter top_n)
  - `__call__()` goi `get_candidates()` internally, apply top_n o day
- [x] Update `src/multi_agent/providers/whale_data_provider.py`
  - Implement `get_candidates()`: tra list `MarketCandidate` tu whale activity aggregation
  - `__call__()` goi `get_candidates()` internally
- [x] Update `src/multi_agent/providers/sniper_signal_provider.py`
  - Implement `get_candidates()`: tra list `MarketCandidate` tu `_passes_filter()`
  - `__call__()` goi `get_candidates()` internally
- [x] Update `src/multi_agent/providers/arbitrage_signal_provider.py`
  - Implement `get_candidates()`: tra full eligible arbitrage candidates sau liquidity/spread filters
  - `__call__()` chi cap final output theo `top_n`
- [x] Update `src/multi_agent/providers/copycat_signal_provider.py`
  - Implement `get_candidates()`: snapshot best event per market without draining buffer
  - Implement `pop_signal_for_market()`: drain target market only during focus evaluation

**Rule:** `get_candidates()` KHONG ap dung final signal filter (top-N, best-1). No tra pool day du de coordinator gop.

### 1b. OverlapCoordinator

- [x] Tao `src/multi_agent/overlap_coordinator.py`
  - Constructor nhan `list[FocusAwareProvider]` (chi providers implement Protocol)
  - Method `async refresh()`: collect candidates -> merge -> score -> build focus set
  - Property `focus_set: frozenset[str]` (market_ids) - protected by `asyncio.Lock`
  - Fallback: neu refresh that bai -> giu focus set cu (last-known snapshot)
  - `min_candidate_sources` default = 1 (configurable)

### 1c. Config va Orchestrator

- [x] Update `src/multi_agent/models.py`: them `OverlapConfig` dataclass
  ```
  enabled: bool = True
  focus_refresh_seconds: int = 30
  focus_size: int = 0          # 0 = all candidates
  per_agent_focus_quota: int = 0  # 0 = all focus markets per agent
  min_candidate_sources: int = 1   # bat dau 1, tang sau khi co data
  min_coverage_agents: int = 0     # 0 = all healthy agents
  coverage_window_seconds: int = 180
  require_overlap_for_consensus: bool = True
  fallback_allow_uncoordinated: bool = False
  source_weights: dict[str, float] = field(default_factory=dict)
  domain_pools: dict[str, DomainPoolConfig] = field(default_factory=dict)
  ```
- [x] Update `control_config.yaml`: them section `multi_agent.overlap` voi hard-overlap defaults tren
- [x] Update `src/multi_agent/orchestrator.py`
  - Khoi tao `OverlapCoordinator` neu `config.overlap.enabled`
  - Chay `coordinator.refresh()` loop rieng (khong dong bo voi agent intervals)
  - Pass `focus_set` snapshot vao `evaluate_market()` context khi goi agents

### 1d. BaseAgent extension

- [x] Update `src/multi_agent/base_agent.py`
  - Them `evaluate_market(market_id, *, context) -> AgentSignal | None`
  - Default: `return None` (KHONG goi `evaluate()`)
  - Them docstring: "Override to participate in overlap coordination"

### 1e. Soft mode logging

- [x] Emit overlap metrics/logs:
  - `overlap_focus_size`
  - `overlap_market_coverage_ratio`
  - `overlap_agent_quota_satisfaction_ratio`
- [x] Chua block consensus (require_overlap_for_consensus=False)

**Exit criteria Phase 1:**

- [x] He thong report duoc overlap coverage ratio
- [x] Khong co regression cho consensus hien tai
- [x] `isinstance(provider, FocusAwareProvider)` tra `True` cho ca 3 providers

---

## Phase 2 - Hard Overlap Gate

- [x] Tao `src/multi_agent/coverage_tracker.py`
  - Track agent x market_id evaluations trong rolling window
  - Method `covered_agents(market_id, within_seconds) -> int`
- [x] Update `src/multi_agent/ensemble_voter.py`
  - Inject `CoverageTracker` (optional)
  - Them overlap gate truoc consensus logic:
    ```python
    if config.require_overlap_for_consensus:
        if coverage_tracker.covered_agents(market_id, within=coverage_window) < min_coverage_agents:
            self._logger.info("consensus blocked_by_overlap market=%s", market_id)
            return None
    ```
- [x] Set `require_overlap_for_consensus=True` trong config
- [x] Gate chi enforce khi `overlap.enabled=true`

**Exit criteria Phase 2:**

- [x] Test case: consensus bi block khi coverage < threshold
- [x] Test case: consensus pass khi coverage >= threshold
- [x] Log co reason `blocked_by_overlap`

---

## Phase 3 - Agent evaluate_market() Implementation

- [x] `NewsAgent.evaluate_market(market_id, context)`: evaluate specific market_id thay vi scan global
- [x] `SniperAgent.evaluate_market(market_id, context)`: evaluate specific market_id
- [x] `WhaleAgent.evaluate_market(market_id, context)`: check whale activity cho specific market_id
- [x] `ArbitrageAgent.evaluate_market(market_id, context)`: evaluate specific focus market from provider candidates
- [x] `CopycatAgent.evaluate_market(market_id, context)`: pop target-market signal from copycat buffer
- [x] `ReaderAgent.evaluate_market(market_id, context)`: evaluate specific context payload when provider is wired
- [x] `CoverageTracker` ghi nhan agents nao da goi `evaluate_market()` (khong tinh fallback `evaluate()`)

**Exit criteria Phase 3:**

- [x] Enabled focus-capable agents evaluate toan bo focus set khi quota=0
- [x] `coverage_tracker.covered_agents(market_id)` tang khi `evaluate_market()` override thuc su duoc goi
- [x] Default no-op `evaluate_market()` khong duoc tinh coverage

---

## Risks Can Theo Doi

- [ ] Phase 0 khong du: sniper scan rong hon nhung whale-hunter van qua it overlap
- [ ] Tang do tre do collect candidates (coordinator goi tat ca providers cung luc)
- [ ] Focus set rong do `min_candidate_sources` qua cao - giu default=1
- [ ] Agent evaluate_market() fallback None -> agent khong contribute vao coverage -> gate qua strict
- [ ] Full focus mode co the tang API/Gemini cost neu candidate universe qua lon; neu can, dat `focus_size` hoac domain allowlist

---

## QA Checklist

### Phase 0
- [ ] Manual log check: sniper emit bao nhieu candidates / cycle
- [ ] Overlap ratio: dem consensus window co >= 2 agents cung market_id

### Phase 1
- [x] `pytest -q tests/multi_agent/test_overlap_coordinator.py`
- [x] `pytest -q tests/multi_agent/test_focus_aware_provider.py`
- [x] `pytest -q tests/multi_agent/test_news_market_provider.py` (get_candidates regression)
- [x] `pytest -q tests/multi_agent/test_whale_data_provider.py` (get_candidates regression)
- [x] `pytest -q tests/multi_agent/test_sniper_signal_provider.py` (get_candidates regression)

### Phase 2
- [x] `pytest -q tests/multi_agent/test_coverage_tracker.py`
- [x] `pytest -q tests/multi_agent/test_ensemble_overlap_gate.py`
- [x] `pytest -q tests/multi_agent/test_orchestrator*.py`

### Phase 3
- [x] `pytest -q tests/multi_agent/test_agent_overlap_evaluation.py`
- [x] Integration check: focus-capable agents evaluate cung focus market_id trong 1 window

### Full compatibility
- [x] `pytest -q tests/multi_agent tests/btc_auto/multi_agent`
