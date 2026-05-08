# Enrichment Signal Cache — Ready-to-Implement Spec

**Ngay:** 2026-04-27  
**Scope chinh:** `src/enrichment/enrichment_service.py`  
**Scope wiring:** `src/live_trading/headless.py`, optional `src/config.py`  
**Muc tieu:** Giam Gemini + Grok billing tren headless live-trading path ma khong lam sai semantics hien tai cua enrichment pipeline

> **Status:** Ready to implement  
> **Supersedes:** Ban nhap cache Grok-only va ban nhap cache toan bo signal truoc do

---

## 1. Boi canh dung voi repo hien tai

### 1.1 Path ap dung

Cache nay chi nham toi path:

```text
src/live_trading/headless.py
  -> _build_enrichment_service()
  -> EnrichmentService(..., event_bus=None)
  -> LiveTradingRuntime.run_cycle()
  -> enrichment_service.enrich_only(candidate)
```

Headless builder hien dung:

- `DataGatherer`
- `DualSignalExtractor`
- `event_bus=None`

Nen day la noi co chi phi API cao nhat va it side effects nhat de cache.

### 1.2 Khong ap dung cho paper/runtime path

`process()` khong duoc cache. Ly do:

- publish signal event
- publish log lines
- paper API telemetry
- optional persistence path

Nhung side effects nay phai chay moi lan goi.

### 1.3 Chi phi API hien tai tren headless path

Trong happy path cua headless builder:

```text
Phase 1 — DataGatherer.gather()
  - Gemini grounded search: 1 call
  - hoac SerpAPI: 1 call
  - hoac Grok fallback search neu nguon truoc fail

Phase 2 — DualSignalExtractor.extract()
  - Gemini synthesis: 1 call
  - Gemini extraction: 1 call
  - Grok search: 1 call
  - Grok extraction: 1 call
  - get_latest_model(): thuong cache noi bo o GrokClient
```

Ket luan thuc te:

- voi `gemini_search + dual extractor`, mot market thuong tieu ton khoang 5 API calls dang ke
- top markets bi scan lap lai nhieu cycle lien tiep
- `LiveTradingRuntime` sort candidates theo `(liquidity, volume)` giam dan, nen cua so top-N thuong on dinh trong vai phut

---

## 2. Muc tieu thiet ke

1. Cache signal o boundary `enrich_only()` de skip toan bo pipeline AI khi hit.
2. Khong thay doi behavior cua `process()`.
3. Khong cache cac result degraded/fallback de tranh keo dai trang thai loi nguon.
4. Khong tra lai cung mot instance mutable tu cache.
5. Giu thay doi nho, cuc bo, de test.

---

## 3. Quyet dinh kien truc

| # | Quyet dinh | Ly do |
|---|-----------|-------|
| D1 | Cache tai `EnrichmentService.enrich_only()` | Day la use-case boundary cua headless runtime |
| D2 | Cache key = `market_id` | Du cho headless cycle hien tai; runtime chon theo market |
| D3 | Cache value = snapshot cua `EnrichedSignalEvent`, khong giu shared object | Tranh mutation leak giua cac cycle |
| D4 | Chi cache clean-success | `success` nhung degraded/fallback van co the phuc hoi o cycle sau |
| D5 | `process()` khong dung cache | Tranh skip publish/log/telemetry |
| D6 | TTL default = 300s, `<= 0` la disable | De tune va de tat trong test/debug |
| D7 | Dung `time.monotonic()` | Phu hop TTL trong process |
| D8 | Lazy eviction theo lookup | Du cho cache nho, khong can policy phuc tap |

---

## 4. Cache eligibility rule

### 4.1 Chi cache khi thoa tat ca dieu kien

```python
enriched.enrichment_status == "success"
and not enriched.degraded
and not enriched.fallback_used
and enriched.penalty_applied <= 0.0
```

### 4.2 Ly do

Repo hien tai encode chat luong degraded trong chinh enrichment result:

- `degraded`
- `fallback_used`
- `penalty_applied`
- `missing_sources`

Neu cache moi `success`, he thong se tiep tuc dung result von duoc tao trong trang thai provider degrade, du provider da hoi lai o cycle sau. Dieu do di nguoc muc tieu “khong doi chat luong decision engine”.

---

## 5. Cau truc du lieu

### 5.1 Type

```python
import time
from typing import Any

self._signal_cache: dict[str, tuple[dict[str, Any], float]] = {}
```

Trong do:

- key: `market_id`
- value[0]: `EnrichedSignalEvent.model_dump(mode="python")`
- value[1]: `expires_at` theo `time.monotonic()`

### 5.2 Tai sao khong cache object truc tiep

`EnrichedSignalEvent` la Pydantic model mutable va chua field mutable nhu `missing_sources: list[str]`. Neu tra lai cung mot object tren nhieu cache hit, bat ky mutation nao tu caller se lam ban cache.

Vi vay:

- khi ghi cache: store `model_dump(...)`
- khi doc cache: reconstruct `EnrichedSignalEvent(**payload)`

---

## 6. API thay doi

### 6.1 `EnrichmentService.__init__`

Them parameter:

```python
signal_cache_ttl_sec: float = 300.0
```

Constructor semantics:

```python
self._signal_cache_ttl = max(float(signal_cache_ttl_sec), 0.0)
self._signal_cache = {}
```

Rule:

- `signal_cache_ttl_sec > 0`: cache enabled
- `signal_cache_ttl_sec <= 0`: cache disabled

---

## 7. Thuat toan `enrich_only()`

### 7.1 Pseudocode chuan

```python
async def enrich_only(self, event: MarketCandidateEvent) -> EnrichedSignalEvent:
    token = _paper_market_id.set(event.market_id)
    try:
        cached = self._get_cached_signal(event.market_id)
        if cached is not None:
            return cached

        gathered = await self.data_gatherer.gather(event)
        enriched = await self._build_enriched_event(event=event, gathered=gathered)
        self._persist(enriched)
        self._maybe_store_cached_signal(enriched)
        return enriched
    finally:
        _paper_market_id.reset(token)
```

### 7.2 Tach helper ro rang

```python
def _get_cached_signal(self, market_id: str) -> EnrichedSignalEvent | None: ...
def _maybe_store_cached_signal(self, enriched: EnrichedSignalEvent) -> None: ...
def _is_cacheable_signal(self, enriched: EnrichedSignalEvent) -> bool: ...
```

### 7.3 `_get_cached_signal()`

Behavior:

1. Neu cache disabled thi return `None`
2. Lookup theo `market_id`
3. Neu expired thi xoa entry roi return `None`
4. Neu hit hop le thi return object moi:

```python
return EnrichedSignalEvent(**cached_payload)
```

### 7.4 `_maybe_store_cached_signal()`

Behavior:

1. Neu cache disabled thi no-op
2. Neu signal khong cacheable thi no-op
3. Store snapshot:

```python
self._signal_cache[enriched.market_id] = (
    enriched.model_dump(mode="python"),
    time.monotonic() + self._signal_cache_ttl,
)
```

---

## 8. `process()` giu nguyen

`process()` khong thay doi logic.

Ly do:

- publish toi publisher
- publish telemetry events
- publish log lines
- semantics cua paper runtime can chay day du moi lan

Cache nay khong duoc can thiep vao `process()`.

---

## 9. File map

| File | Bat buoc | Thay doi |
|------|----------|----------|
| `src/enrichment/enrichment_service.py` | Yes | them TTL param, cache state, helper methods, cache logic trong `enrich_only()` |
| `tests/enrichment/test_enrichment_service.py` | Yes | them test cache hit/miss/expiry/eligibility/object isolation |
| `src/live_trading/headless.py` | Optional | co the truyen explicit TTL tu settings thay vi rely default |
| `src/config.py` | Optional | them `signal_cache_ttl_sec: float = 300.0` |

Khong can sua:

- `src/enrichment/dual_signal_extractor.py`
- `src/enrichment/signal_extractor.py`
- `src/paper_trading/runtime.py`

---

## 10. Ready-to-implement code sketch

```python
from decimal import Decimal
import json
import time
from typing import Any, Awaitable, Callable

class EnrichmentService:
    def __init__(
        self,
        data_gatherer: DataGatherer,
        extractor: SignalExtractor,
        publisher: Any,
        table: Any | None = None,
        event_bus: Any | None = None,
        signal_cache_ttl_sec: float = 300.0,
    ):
        self.data_gatherer: Any = data_gatherer
        self.extractor = extractor
        self.publisher: Any = publisher
        self.table = table
        self._event_bus = event_bus
        self._signal_cache_ttl = max(float(signal_cache_ttl_sec), 0.0)
        self._signal_cache: dict[str, tuple[dict[str, Any], float]] = {}
        ...

    async def enrich_only(self, event: MarketCandidateEvent) -> EnrichedSignalEvent:
        token = _paper_market_id.set(event.market_id)
        try:
            cached = self._get_cached_signal(event.market_id)
            if cached is not None:
                return cached

            gathered = await self.data_gatherer.gather(event)
            enriched = await self._build_enriched_event(event=event, gathered=gathered)
            self._persist(enriched)
            self._maybe_store_cached_signal(enriched)
            return enriched
        finally:
            _paper_market_id.reset(token)

    def _get_cached_signal(self, market_id: str) -> EnrichedSignalEvent | None:
        if self._signal_cache_ttl <= 0:
            return None
        cached = self._signal_cache.get(market_id)
        if cached is None:
            return None
        payload, expires_at = cached
        if time.monotonic() >= expires_at:
            self._signal_cache.pop(market_id, None)
            return None
        return EnrichedSignalEvent(**payload)

    def _maybe_store_cached_signal(self, enriched: EnrichedSignalEvent) -> None:
        if self._signal_cache_ttl <= 0:
            return
        if not self._is_cacheable_signal(enriched):
            return
        self._signal_cache[enriched.market_id] = (
            enriched.model_dump(mode="python"),
            time.monotonic() + self._signal_cache_ttl,
        )

    @staticmethod
    def _is_cacheable_signal(enriched: EnrichedSignalEvent) -> bool:
        return (
            enriched.enrichment_status == "success"
            and not enriched.degraded
            and not enriched.fallback_used
            and enriched.penalty_applied <= 0.0
        )
```

---

## 11. Testing strategy

### 11.1 Required tests

| Test | Muc tieu |
|------|----------|
| `test_enrich_only_cache_hit_skips_gather_and_extract` | hit thi khong goi pipeline |
| `test_enrich_only_first_call_populates_cache` | miss dau tien ghi cache |
| `test_enrich_only_cache_expires_after_ttl` | het TTL thi chay lai pipeline |
| `test_enrich_only_cache_disabled_when_ttl_zero` | TTL 0 thi luon miss |
| `test_enrich_only_does_not_cache_error_signal` | error khong duoc cache |
| `test_enrich_only_does_not_cache_degraded_success` | degraded success khong duoc cache |
| `test_enrich_only_does_not_cache_fallback_success` | fallback success khong duoc cache |
| `test_enrich_only_does_not_cache_penalized_success` | penalty > 0 khong duoc cache |
| `test_enrich_only_cache_isolated_per_market_id` | A/B co entry rieng |
| `test_enrich_only_returns_fresh_object_from_cache` | mutate result cua caller khong lam ban cache |
| `test_process_path_not_affected_by_cache` | `process()` van chay pipeline day du |

### 11.2 Recommended assertions

- `data_gatherer.gather.call_count`
- `extractor.extract.call_count`
- `_persist.call_count`
- cached object `is not` original object
- mutation sau cache hit khong anh huong cache hit tiep theo

---

## 12. Assumptions

| # | Assumption |
|---|------------|
| A1 | Cache la in-memory, per `EnrichmentService` instance |
| A2 | Headless runtime la single-process cho scope hien tai |
| A3 | `candidate.implied_prob_yes` van luon fresh vi lay ngoai cache |
| A4 | `created_at` va `event_id` cua cached signal duoc giu nguyen theo lan compute dau tien |
| A5 | Khong can cache invalidation chu dong ngoai TTL |

---

## 13. Non-goals

- Khong cache rieng tung phase cua enrichment
- Khong cache `process()`
- Khong persist cache qua restart
- Khong them Redis/Memcached
- Khong doi scoring/decision semantics

---

## 14. Known limitations

- Restart se cold-start cache lai.
- Neu breaking news xay ra trong TTL window, signal co the stale toi da bang TTL.
- Cache key chi theo `market_id`; neu sau nay enrichment phu thuoc them runtime mode hay profile, key phai mo rong.

---

## 15. Implementation order

1. Sua `EnrichmentService` theo section 6-7.
2. Them test cache trong `tests/enrichment/test_enrichment_service.py`.
3. Optional: expose TTL trong `Settings` va truyen tu `headless.py`.
4. Optional: them log `enrich_only.cache_hit`, `enrich_only.cache_miss`, `enrich_only.cache_store`, `enrich_only.cache_expired`.
