# Shared Market Pool Design

Date: 2026-04-24
Status: Approved with required changes before implementation
Scope: Cải tiến market selection và agent consensus cho `src.multi_agent` nhằm tăng tần suất ra lệnh mà không hạ chất lượng vote.

## 1. Vấn Đề Hiện Tại

Hệ thống multi-agent hiện hiếm khi đạt consensus đủ mạnh để đặt lệnh. Nguyên nhân chính không phải chỉ nằm ở threshold, mà nằm ở market universe và cách provider tham gia overlap.

### 1.1 Fetch pool không overlap

`news_reader` và `arbitrage` mỗi provider đang fetch riêng `50` markets từ Polymarket Gamma. `sniper` fetch `1000` markets với criteria riêng. Vì mỗi provider nhìn một tập market khác nhau, xác suất nhiều agent cùng đánh giá một market trong cùng cycle thấp.

Kết quả là `EnsembleVoter` khó nhận đủ signals cùng `market_id`, kể cả khi từng agent riêng lẻ có tín hiệu hợp lệ.

### 1.2 Whale/copycat chưa có targeted market lookup đủ mạnh

Code hiện tại đã có `WhaleAgent.evaluate_market()` và `CopycatAgent.evaluate_market()`, nhưng path này vẫn phụ thuộc nhiều vào dữ liệu event/buffer sẵn có:

- `WhaleAgent.evaluate_market()` gọi provider để load rows rồi tìm market, chưa có targeted pull tối ưu theo `market_id`.
- `CopycatAgent.evaluate_market()` có `pop_signal_for_market()`, nhưng chủ yếu dựa vào buffer event hiện có.

Vấn đề không phải là hai agent này hoàn toàn không support `evaluate_market()`, mà là chúng chưa có cơ chế cache-first/pull-on-demand đủ tốt để vote cho focus markets.

### 1.3 Focus size cố định quá nhỏ

`focus_size: 3` làm hệ thống bỏ qua market tốt khi có nhiều candidate mạnh trong cùng cycle. Ngược lại, nếu cycle ít tín hiệu, top-3 vẫn có thể ép agents đánh giá market chất lượng thấp.

### 1.4 Provider sync/blocking làm méo timeout

`WhaleDataProvider.get_candidates()` hiện gọi repository sync trong async path. Khi repository query chậm, event loop có thể bị nghẽn, làm các provider khác nhìn như timeout dù Gamma/API không thật sự chậm.

Điểm này phải xử lý trước hoặc cùng Phase 1. Nếu không, `SharedMarketPool` vẫn có thể bị nghẽn trong overlap refresh.

## 2. Mục Tiêu

- Tăng tần suất đặt lệnh lên khoảng `1-5 orders/day`.
- Giữ `min_consensus: 3`, không hạ threshold chất lượng.
- Giảm duplicate Gamma calls, không tăng tổng API pressure.
- Giữ logic filter/scoring riêng của từng provider.
- Không làm vỡ `force_evaluate()`, fallback uncoordinated, và các path agent evaluate hiện có.
- Cải thiện observability để debug được provider nào đang chậm, provider nào đang đóng góp candidate.

## 3. Giải Pháp Tổng Thể

Thiết kế mới gồm bốn thay đổi, triển khai theo phase:

| Phase | Thay đổi | Mục tiêu |
|---|---|---|
| 0 | Fix blocking provider path | Tránh whale/repository làm nghẽn event loop |
| 1 | SharedMarketPool backward-compatible | Các provider dùng chung market universe |
| 2 | Score normalization + dynamic focus | Chọn focus markets theo quality thay vì fixed top-N |
| 3 | Targeted whale/copycat evaluate_market | Cho whale/copycat vote khi có dữ liệu liên quan |
| 4 | Tuning + observability | Tune threshold và kiểm chứng bằng local debug |

## 4. Architecture

```text
AgentOrchestrator
  |
  | owns
  v
SharedMarketPool
  |
  | cached list[RawMarket]
  v
OverlapCoordinator.refresh()
  |
  | passes pool to providers
  v
NewsMarketProvider.get_candidates(pool)
ArbitrageSignalProvider.get_candidates(pool)
SniperSignalProvider.get_candidates(pool or None)
WhaleDataProvider.get_candidates()
CopycatSignalProvider.get_candidates()
  |
  v
Normalize provider scores
  |
  v
Merge candidates + diversity bonus
  |
  v
Dynamic focus selection
  |
  v
BaseAgent.run_loop(... focus_context_provider ...)
  |
  v
Agent.evaluate_market(market_id)
  |
  v
EnsembleVoter
```

### Ownership Decision

`SharedMarketPool` nên được owned bởi `AgentOrchestrator`, không chỉ bởi `OverlapCoordinator`.

Lý do:

- `OverlapCoordinator` cần pool để refresh focus set.
- Agents/provider cũng có thể được gọi qua `force_evaluate()` hoặc fallback uncoordinated.
- Nếu pool chỉ nằm trong coordinator, các path ngoài overlap không dùng được cache chung.

`AgentOrchestrator` tạo `SharedMarketPool`, inject vào `OverlapCoordinator`, và có thể inject vào providers nếu provider cần tự fallback.

## 5. Component A - SharedMarketPool

### 5.1 Trách nhiệm

`SharedMarketPool` fetch và cache market list từ Gamma API. Nó là nguồn market chung cho các provider cần scan Gamma markets.

### 5.2 Interface

```python
@dataclass(slots=True)
class SharedPoolConfig:
    enabled: bool = True
    fetch_limit: int = 2000
    min_liquidity: float = 200.0
    staleness_seconds: float = 25.0
    order: str = "endDate"
    timeout_seconds: float = 10.0


class SharedMarketPool:
    async def get_markets(self, *, force_refresh: bool = False) -> list[RawMarket]:
        """Return cached markets, refreshing when stale."""

    def is_stale(self) -> bool:
        """Return True when cache should be refreshed."""

    def snapshot(self) -> dict[str, object]:
        """Return observability state: count, age, last error, last refresh duration."""
```

### 5.3 Fetch Semantics

Initial implementation uses one Gamma fetch:

```python
await gamma_client.fetch_markets(
    active_only=True,
    order=config.order,
    limit=config.fetch_limit,
)
```

Then pre-filter:

- `closes_at > now`
- `liquidity >= min_liquidity`
- valid `yes_price/no_price`
- valid token IDs

### 5.4 Ordering Risk

If `order=endDate`, the pool is biased toward markets near close. This may be acceptable for Phase 1, but design must keep `order` configurable.

Possible later improvement:

- fetch by `endDate`
- fetch by `volume`
- fetch by `liquidity`
- dedupe by `market_id`

Do not add multi-pass fetch in Phase 1 unless a single ordered pool misses too many useful markets.

### 5.5 Staleness and Concurrency

- Use `asyncio.Lock` with double-check locking.
- If refresh fails and old pool exists, return old pool and log warning.
- If refresh fails and no old pool exists, return `[]` and log warning.
- Do not crash `OverlapCoordinator`.

Required logs:

```text
shared_pool_fetch_start limit=2000 order=endDate min_liquidity=200.0
shared_pool_fetch_done raw_count=2000 filtered_count=1432 elapsed_ms=812.4
shared_pool_fetch_failed error=...
shared_pool_cache_hit count=1432 age_seconds=12.3
```

## 6. Component B - Provider Interface Migration

### 6.1 Backward-Compatible Interface

Do not switch hard from `get_candidates()` to `get_candidates(pool)`.

Use backward-compatible signature:

```python
async def get_candidates(
    self,
    pool: Sequence[RawMarket] | None = None,
) -> list[MarketCandidate]:
    ...
```

Rules:

- If `pool is not None`, provider filters/scores the provided pool.
- If `pool is None`, provider keeps current behavior and fetches/uses its own source.
- Existing agent paths keep working.
- `OverlapCoordinator` can pass pool when available.

### 6.2 Provider Migration Plan

| Provider | Phase 1 behavior |
|---|---|
| `NewsMarketProvider` | Use shared pool when provided; fallback fetch `fetch_limit=50` when not |
| `ArbitrageSignalProvider` | Use shared pool when provided; fallback fetch `fetch_limit=50` when not |
| `SniperSignalProvider` | Can use shared pool when provided if pool has enough markets; fallback fetch `fetch_limit=1000` |
| `WhaleDataProvider` | Not Gamma-pool based; keep own candidate path |
| `CopycatSignalProvider` | Event-buffer based; keep own candidate path |

### 6.3 Protocol Change

`FocusAwareProvider` should accept optional pool:

```python
@runtime_checkable
class FocusAwareProvider(Protocol):
    async def get_candidates(
        self,
        pool: Sequence[RawMarket] | None = None,
    ) -> list[MarketCandidate]:
        ...
```

Because this is a protocol, all concrete providers must be updated in the same phase to avoid type/runtime drift.

## 7. Component C - Score Normalization

Dynamic focus threshold is unsafe until scores share a common scale.

Current score scales differ:

| Provider | Current score scale |
|---|---|
| News | roughly `0..1` |
| Arbitrage | roughly `0..1` |
| Sniper | roughly `0..0.5` |
| Whale | count-based, can exceed `1` |
| Copycat | `wallet_score * size`, can be very large |

### 7.1 Required Contract

Every provider candidate used by overlap must expose a normalized score in `[0.0, 1.0]`.

Preferred implementation:

```python
MarketCandidate(
    market_id=...,
    source_agent=...,
    base_score=normalized_score,  # always 0..1 for overlap
    metadata={
        "raw_score": raw_score,
        ...
    },
)
```

Do not use dynamic `focus_score_threshold` until this is true.

### 7.2 Normalization Suggestions

| Provider | Normalized score |
|---|---|
| News | existing score clamped to `[0,1]` |
| Arbitrage | existing composite score clamped to `[0,1]` |
| Sniper | `abs(yes_price - 0.5) / 0.5` |
| Whale | `min(dominant_whale_count / 5, 1.0)` plus optional average wallet score |
| Copycat | combine wallet score and size with cap, e.g. `0.7 * wallet_score/100 + 0.3 * min(size/500, 1)` |

## 8. Component D - Dynamic Focus Selection

### 8.1 Config

Add fields to `OverlapConfig`:

```python
@dataclass(slots=True)
class OverlapConfig:
    enabled: bool = True
    focus_refresh_seconds: int = 30

    # Legacy fixed focus. Kept for backward compatibility.
    focus_size: int = 0

    # New dynamic focus.
    focus_score_threshold: float = 0.55
    max_focus_size: int = 10
    min_focus_size: int = 1
    dynamic_focus_enabled: bool = False

    provider_timeout_seconds: float = 15.0
    min_candidate_sources: int = 1
    min_coverage_agents: int = 0
    coverage_window_seconds: int = 180
    require_overlap_for_consensus: bool = True
    fallback_allow_uncoordinated: bool = False
    source_weights: dict[str, float] = field(default_factory=dict)
    domain_pools: dict[str, DomainPoolConfig] = field(default_factory=dict)
    shared_pool: SharedPoolConfig = field(default_factory=SharedPoolConfig)
```

### 8.2 Selection Algorithm

```python
selected_raw = sort_by_aggregate_score(candidates)

if dynamic_focus_enabled:
    above = [item for item in selected_raw if item.aggregate_score >= focus_score_threshold]
    if len(above) < min_focus_size:
        above = selected_raw[:min_focus_size]
    return above[:max_focus_size]

if focus_size == 0:
    return selected_raw
return selected_raw[:focus_size]
```

Keep current diversity bonus:

```python
diversity_bonus = 0.15 * max(len(sources) - 1, 0)
```

But only after score normalization.

> **Phase 4 deferral**: Cross-batch min-max normalisation is not yet implemented.
> `base_score` values are used as-is from each provider. A provider that emits
> higher absolute scores will currently dominate `aggregate_score`. This is
> tracked in `overlap_coordinator.py` with a `NOTE(Phase 4)` comment and should
> be implemented in Phase 4 tuning once real traffic data is available.

## 9. Component E - Whale/Copycat Targeted Evaluation

### 9.1 Principle

Whale and copycat should stay event-driven. `evaluate_market(market_id)` should ask:

> Do you have meaningful recent data for this market?

No data means abstain, not negative vote.

### 9.2 Agent Config

Extend `AgentRuntimeConfig` or add agent-specific nested config:

```python
evaluate_cache_window_seconds: int = 600
evaluate_pull_timeout_seconds: float = 3.0
```

For minimal disruption, these can initially be parsed as optional fields on `AgentRuntimeConfig`.

### 9.3 Whale Lookup

Targeted whale evaluation:

1. Check recent cached whale activity by `market_id`.
2. If cache miss, query repository for top wallets/trades related to that market.
3. Enforce `evaluate_pull_timeout_seconds`.
4. Return `AgentSignal` only when dominant side is clear.
5. On timeout/error, log and return `None`.

Important implementation requirement:

- Repository calls must not block the event loop.
- Use async repository methods or `asyncio.to_thread(...)`.

### 9.4 Copycat Lookup

Targeted copycat evaluation:

1. Check buffer for matching `market_id`.
2. Check recent position cache if available.
3. Optionally pull wallet-copy repository by `market_id`.
4. Return signal only when wallet score and side are strong enough.
5. On timeout/error, return `None`.

## 10. Phase 0 - Fix Blocking Provider Path

This phase should happen before SharedMarketPool or together with it.

Tasks:

- Wrap sync repository calls in `WhaleDataProvider` with `asyncio.to_thread(...)`.
- Add elapsed-time logs around wallet profile/trade fetches.
- Ensure one slow wallet repository query cannot block Gamma provider tasks.
- Add tests proving overlap can still complete when whale repository is slow.

Required logs:

```text
whale_repo_profile_fetch_start
whale_repo_profile_fetch_done count=... elapsed_ms=...
whale_repo_trade_fetch_slow wallet=... elapsed_ms=...
```

## 11. Implementation Plan

### Phase 0 - Event loop protection

- Fix `WhaleDataProvider` sync blocking.
- Add slow-call logs.
- Add tests with fake slow repository.

### Phase 1 - SharedMarketPool

- Add `src/multi_agent/shared_market_pool.py`.
- Add `SharedPoolConfig` to models.
- Make `AgentOrchestrator` own `SharedMarketPool`.
- Inject pool into `OverlapCoordinator`.
- Update `FocusAwareProvider` protocol.
- Update `NewsMarketProvider`, `ArbitrageSignalProvider`, and optionally `SniperSignalProvider` to accept optional pool.
- Keep no-pool fallback behavior.

### Phase 2 - Normalization and dynamic focus

- Normalize `MarketCandidate.base_score` to `[0,1]` for overlap candidates.
- Add `dynamic_focus_enabled`, `focus_score_threshold`, `min_focus_size`, `max_focus_size`.
- Keep legacy `focus_size` path as default until tested.
- Add local debug summary for focus selection.

### Phase 3 - Targeted whale/copycat evaluate_market

- Add cache-first lookup for whale/copycat.
- Add pull-on-demand with strict timeout.
- Ensure timeout returns `None`, not health degradation.
- Add tests around abstain behavior.

### Phase 4 - Tuning

- Run logs-only summary mode.
- Monitor:
  - pool size
  - provider candidate count
  - focus count
  - provider elapsed time
  - consensus pass/block reasons
  - orders/day in dry-run first

## 12. Config Proposal

```yaml
multi_agent:
  overlap:
    enabled: true
    focus_refresh_seconds: 30

    # Legacy path. Keep until dynamic focus is validated.
    focus_size: 3

    # New path.
    dynamic_focus_enabled: false
    focus_score_threshold: 0.55
    max_focus_size: 10
    min_focus_size: 1

    per_agent_focus_quota: 2
    provider_timeout_seconds: 10
    min_candidate_sources: 1
    min_coverage_agents: 1
    coverage_window_seconds: 180
    require_overlap_for_consensus: true
    fallback_allow_uncoordinated: true
    source_weights: {}
    domain_pools: {}

    shared_pool:
      enabled: true
      fetch_limit: 2000
      min_liquidity: 200.0
      staleness_seconds: 25
      order: endDate
      timeout_seconds: 10

  agents:
    whale_hunter:
      evaluate_cache_window_seconds: 600
      evaluate_pull_timeout_seconds: 3.0

    copycat:
      evaluate_cache_window_seconds: 600
      evaluate_pull_timeout_seconds: 3.0
```

## 13. Error Handling

| Scenario | Behavior |
|---|---|
| Shared pool fetch fails with old pool | Return old pool, log warning |
| Shared pool fetch fails with no pool | Return empty list, log warning |
| Provider scoring throws | Log warning, treat provider as empty candidate list |
| Provider timeout | Log warning, continue with other providers |
| Whale/copycat targeted pull timeout | Return `None` abstain |
| 0 markets pass threshold | Pick top `min_focus_size` if available |
| Pool is empty | Focus empty, cycle skip |
| Score outside `[0,1]` | Clamp and log warning in debug/summary |

## 14. Observability Requirements

Logs-only summary mode should make one refresh cycle readable:

```text
shared_pool_fetch_done raw_count=2000 filtered_count=1432 elapsed_ms=812.4
provider_score_done provider=NewsMarketProvider candidate_count=34 elapsed_ms=8.1
provider_score_done provider=ArbitrageSignalProvider candidate_count=12 elapsed_ms=6.4
provider_score_done provider=SniperSignalProvider candidate_count=196 elapsed_ms=13.2
overlap_refresh_done candidate_count=242 focus_count=7 had_failures=False elapsed_ms=934.0
focus_selected markets=m1:0.82,m2:0.77,m3:0.71
```

Avoid flooding logs with every `market_candidate_skip` in normal debug mode.

## 15. Acceptance Criteria

- `pytest tests/multi_agent` passes.
- Existing `python -m src.multi_agent.local_debug --logs-only` still works.
- Existing provider calls without pool still work.
- Overlap refresh with shared pool does not increase Gamma call count versus current setup.
- A slow whale repository fake does not block news/arbitrage/sniper provider scoring.
- Dynamic focus can be disabled with config and legacy `focus_size` behavior remains intact.
- Logs show provider elapsed time and candidate count per cycle.

## 16. Decision Log

### D1 - Shared pool instead of increasing every provider fetch_limit

Chosen because it aligns provider market universe without multiplying Gamma calls.

### D2 - Backward-compatible provider interface

Chosen because current agents and force-evaluate paths call `get_candidates()` without arguments.

### D3 - Orchestrator owns SharedMarketPool

Chosen because market pool is shared runtime infrastructure, not only overlap internals.

### D4 - Normalize before dynamic focus

Chosen because current provider scores are not comparable. Threshold selection before normalization would be unstable.

### D5 - Abstain for missing whale/copycat data

Chosen because no data is not a negative vote. It should not block consensus.

### D6 - Phase 0 event-loop protection

Chosen because current sync repository calls can make unrelated providers appear slow or timed out.

## 17. Open Questions

- Is `order=endDate` enough for `fetch_limit=2000`, or should Phase 2 add multi-order pool fetch?
- What is the right normalized whale/copycat scoring formula after real data inspection?
- Should `dynamic_focus_enabled` default to `false` for first deploy and be enabled after observing dry-run metrics?
- Should `SniperSignalProvider` fully migrate to shared pool in Phase 1 or keep fallback fetch until pool quality is proven?
