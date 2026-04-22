# SniperSignalProvider — Domain-Agnostic Redesign

Date: 2026-04-21  
Last updated: 2026-04-22  
Status: Implemented  
Supersedes: `2026-04-21-sniper-signal-provider-design.md` (original BTC-only design)

---

## 1. Understanding Summary

- **Problem:** `SniperSignalProvider._passes_filter()` hard-locks sniper vào BTC qua `btc_keyword` → sniper chỉ contribute BTC candidates cho `OverlapCoordinator` → overlap với `news_reader` và `whale_hunter` kém
- **Solution:** Bỏ hoàn toàn `btc_keyword` — sniper trở thành domain-agnostic: bất kỳ market nào có `yes_price` lệch mạnh khỏi 0.5 là sniper opportunity
- **Quality control:** Tăng `min_gap=0.20` (từ 0.15) + thêm `top_n=10` cap để bù cho việc mở rộng scope
- **Non-goals:** Không rename agent/provider, không thay đổi signal schema, không thay đổi confidence formula, không thay đổi Gemini filter prompt

---

## 2. Changes Required

| File | Thay đổi |
|---|---|
| `src/multi_agent/providers/sniper_signal_provider.py` | Xóa `btc_keyword`, thêm `top_n`, tăng `min_gap` default, sửa `_passes_filter()`, sửa `get_candidates()` |
| `src/multi_agent/docs/2026-04-21-sniper-signal-provider-design.md` | Thêm note "superseded by" |
| `src/multi_agent/docs/2026-04-20-multi-agent-runtime-provider-mapping.md` | Update config table section 3.4 |

---

## 3. Config Changes

### Before

```python
@dataclass
class SniperSignalProviderConfig:
    btc_keyword: str = "btc"       # ← xóa
    min_gap: float = 0.15          # ← tăng lên 0.20
    min_liquidity: float = 1_000.0
    min_volume: float = 5_000.0
    # top_n: không có
```

### After

```python
@dataclass
class SniperSignalProviderConfig:
    min_gap: float = 0.20          # tăng từ 0.15 — bù cho scope mở rộng
    min_liquidity: float = 1_000.0
    min_volume: float = 5_000.0
    top_n: int = 10                # mới — cap trên số candidates trả về
```

---

## 4. Logic Changes

### `_passes_filter()` — before

```python
def _passes_filter(self, market: RawMarket) -> bool:
    cfg = self._config
    question = market.question.lower()
    gap = abs(market.yes_price - 0.5)
    return (
        cfg.btc_keyword.lower() in question    # ← dòng này bị xóa
        and market.liquidity >= cfg.min_liquidity
        and market.volume >= cfg.min_volume
        and gap > cfg.min_gap
    )
```

### `_passes_filter()` — after

```python
def _passes_filter(self, market: RawMarket) -> bool:
    cfg = self._config
    gap = abs(market.yes_price - 0.5)
    return (
        market.liquidity >= cfg.min_liquidity
        and market.volume >= cfg.min_volume
        and gap > cfg.min_gap
    )
```

### `get_candidates()` — before

```python
async def get_candidates(self) -> list[MarketCandidate]:
    markets = await self._gamma.fetch_markets(active_only=True)
    candidates = [self._to_candidate(m) for m in markets if self._passes_filter(m)]
    candidates.sort(key=lambda c: c.base_score, reverse=True)
    return candidates   # ← không giới hạn số lượng
```

### `get_candidates()` — after

```python
async def get_candidates(self) -> list[MarketCandidate]:
    markets = await self._gamma.fetch_markets(active_only=True)
    candidates = [self._to_candidate(m) for m in markets if self._passes_filter(m)]
    candidates.sort(key=lambda c: c.base_score, reverse=True)
    return candidates[: self._config.top_n]   # ← apply top_n cap
```

> `__call__()` không thay đổi — đã trả `list[dict]`, iterate từ `get_candidates()`.

---

## 5. Confidence Formula (không thay đổi)

```
gap  = |yes_price − 0.5|
conf = (gap − min_gap) / (0.5 − min_gap)   clamped to [0, 1]
```

Với `min_gap=0.20`, ví dụ:

| yes_price | gap  | conf  |
|-----------|------|-------|
| 0.72      | 0.22 | 0.067 |
| 0.80      | 0.30 | 0.333 |
| 0.90      | 0.40 | 0.667 |
| 0.95      | 0.45 | 0.833 |

Bar cao hơn (min_gap 0.15 → 0.20): market yes_price=0.72 có conf=0.20 trước, nay chỉ còn 0.067 → sniper tự nhiên ưu tiên market có edge mạnh hơn.

---

## 6. Impact on Overlap Coordination

### Before
- `get_candidates()` chỉ trả BTC markets
- Overlap với `news_reader` (global) chỉ xảy ra khi BTC market lọt vào top-N news
- Overlap với `whale_hunter` (whale-active) chỉ xảy ra khi whale trade BTC

### After
- `get_candidates()` trả top-10 market có price extremity cao nhất trên **mọi domain**
- Sniper và `news_reader` rất dễ overlap vì cả hai đều scan global active markets
- Sniper và `whale_hunter` overlap khi whale-active market cũng có extreme pricing
- `OverlapCoordinator.diversity_bonus` tự động tăng aggregate_score cho market xuất hiện ở nhiều sources

---

## 7. Edge Cases

| Scenario | Behavior |
|---|---|
| Không có market nào pass filter | `get_candidates()` → `[]` → `__call__()` → `[]` → agent trả `None` |
| `top_n = 0` | `candidates[:0]` → `[]` → agent trả `None` |
| `min_gap = 0.5` | `gap > 0.5` không thể xảy ra khi `yes_price ∈ [0, 1]` → **luôn 0 candidates** |
| Gamma API fail | Exception propagate lên → agent `consecutive_errors++` → backoff |
| Market có `yes_price = 0.5` chính xác | `gap = 0 ≤ min_gap` → bị filter |

---

## 8. Decision Log

| # | Quyết định | Alternatives | Lý do |
|---|---|---|---|
| 1 | Xóa `btc_keyword` hoàn toàn | Deprecated giữ lại / đổi thành `keywords: list[str]` | Clean break — không để lại dead config field; operator muốn domain filter nên dùng `NewsMarketProvider` |
| 2 | `min_gap=0.20` (từ 0.15) | Giữ 0.15 / tăng cao hơn 0.25 | Bù cho scope mở rộng — bar cao hơn giữ sniper focused vào markets có edge thật |
| 3 | `top_n=10` | Không giới hạn / top_n=5 | Bounds output size cho coordinator; 10 đủ để contribute diverse candidates mà không spam focus pool |
| 4 | Không rename agent | Rename thành "PriceExtremityAgent" | Sniper vẫn semantically đúng — "bắn" vào market có pricing rõ ràng |
| 5 | Không thay đổi confidence formula | Scale lại sau khi bỏ keyword | Formula vẫn đúng, chỉ `min_gap` thay đổi đã đủ điều chỉnh sensitivity |

---

## 9. Post-Implementation Fixes (2026-04-22)

Sau khi implementation, 4 issues được phát hiện qua code review và fixed:

| # | Issue | Fix |
|---|---|---|
| F1 | `question` thiếu trong `__call__()` output và `_to_candidate()` metadata | Thêm `"question": market.question` vào `metadata` và `_to_signal()` |
| F2 | `_logger` là instance var với hardcoded name (inconsistent với `WhaleDataProvider`) | Đổi thành module-level `_logger = logging.getLogger(__name__)` |
| F3 | `_compute_confidence()` dùng if-chain để clamp thay vì `max(0.0, min(1.0, v))` | Sử dụng single-line clamp |
| F4 | `top_n` cap không được log — operator không biết có bao nhiêu candidates bị drop | Thêm `_logger.debug(...)` trong `get_candidates()` khi `len(all) > top_n` |

### Decision Log bổ sung

| # | Quyết định | Lý do |
|---|---|---|
| F1 | Thêm `question` vào cả `metadata` lẫn `_to_signal()` | Consistency với `WhaleDataProvider`; SniperAgent hiện không dùng nhưng field sẵn có cho future Gemini prompt enhancement |
| F2 | Module-level `_logger` | Convention nhất quán trong toàn bộ `providers/` package |
| F4 | Log ở `DEBUG` level (không phải `INFO`) | Capping là expected behavior, không cần noise ở production logs |

## 10. Tests

| Test | Behaviour được lock |
|---|---|
| `test_sniper_signal_provider_returns_ranked_candidates` | Ranking đúng theo gap, confidence formula, size=0, indicators={} |
| `test_sniper_signal_provider_returns_empty_list_when_no_candidate_passes` | Filter đúng: liquidity/volume/gap |
| `test_sniper_signal_provider_maps_no_direction_for_price_below_half` | YES/NO direction mapping |
| `test_sniper_signal_provider_get_candidates_returns_focus_metadata` | `source_agent` + `direction` trong metadata |
| `test_sniper_signal_provider_confidence_clamps_when_min_gap_zero` | Confidence clamp tại boundaries |
| `test_question_is_included_in_signal_output` | `question` có mặt trong `__call__()` dict |
| `test_question_is_present_in_candidate_metadata` | `question` có mặt trong `MarketCandidate.metadata` |
| `test_compute_confidence_returns_zero_at_min_gap_boundary` | `gap == min_gap` → 0.0 (not strictly greater) |
| `test_compute_confidence_clamps_to_one_at_max_gap` | `yes_price=0 or 1` → 1.0 |
| `test_top_n_caps_returned_candidates` | Đúng top-N theo gap khi vượt quá limit |
| `test_top_n_zero_returns_empty` | `top_n=0` → `[]` |
| `test_top_n_larger_than_candidates_returns_all` | `top_n > len(candidates)` → tất cả pass |
