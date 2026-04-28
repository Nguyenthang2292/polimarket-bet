# Error Backoff Cache + Per-Market Execution Skip — Design Spec

**Ngày:** 2026-04-28
**Scope chính:** `src/enrichment/enrichment_service.py`, `src/live_trading/runtime.py`
**Mục tiêu:** Ngăn Grok API bị spam khi enrichment fail hoặc execution fail liên tục

> **Status:** Ready to implement
> **Liên quan:** `docs/2026-04-27-grok-api-call-cache-design.md` (design cache gốc)

---

## 1. Bối cảnh và vấn đề

### 1.1 Design cache gốc đã làm được

Cache tại `enrich_only()` với TTL 300s cho **clean success** (`success + not degraded + not fallback + penalty == 0`). Cache hit → toàn bộ Grok/Gemini pipeline bị skip.

### 1.2 Ba lỗ hổng còn lại

| ID | Scenario | Hậu quả |
|----|----------|----------|
| A | `enrich_only()` throw exception (Grok API error, network error) | Không có gì được cache → cycle sau gọi Grok lại |
| B | `enrich_only()` return degraded/fallback/error result | `_is_cacheable_signal()` = False → không cache → cycle sau gọi Grok lại |
| C | Execution fail (ví dụ CLOB 403 geoblocked) nhưng scan không dừng | Sau khi signal cache TTL hết (300s), Grok bị gọi lại cho các market đó |

### 1.3 Bằng chứng thực tế (Telegram logs)

Markets 1809615 và 1809592 bị retry lặp đi lặp lại dù đều fail với `CLOB order failed: PolyApiException[status_code=403, error_message={'error': 'Trading restricted in your region'}]`.

---

## 2. Mục tiêu thiết kế

1. Ngăn Grok/Gemini API bị gọi lặp lại cho market có enrichment failure gần đây (fix A+B).
2. Ngăn execution tiếp tục được attempt cho market có execution failure gần đây (fix C).
3. Không thay đổi logic `_signal_cache` (chỉ cache clean success — giữ nguyên design gốc).
4. Không coupling enrichment layer với execution layer.
5. TTL của error backoff và execution skip có thể tune độc lập.

---

## 3. Quyết định kiến trúc

| # | Quyết định | Lý do |
|---|-----------|-------|
| D1 | `_error_backoff` riêng biệt trong `EnrichmentService`, không gộp vào `_signal_cache` | Giữ nguyên invariant "signal cache chỉ chứa clean success" |
| D2 | `_execution_skip` trong `LiveTradingRuntime`, không trong `EnrichmentService` | Execution failure là concern của runtime, không phải enrichment |
| D3 | Khi trong error backoff, `enrich_only()` return synthetic error event (không raise) | Caller không cần biết là backoff hay lỗi thật; vẫn nhận được `EnrichedSignalEvent` |
| D4 | `_execution_skip` check xảy ra trước `enrich_only()` trong vòng lặp | Bỏ qua hoàn toàn: không gọi Grok, không gọi Gemini, không execute |
| D5 | `error_backoff_ttl_sec` default = 120s | Ngắn hơn signal TTL (300s) để retry sau 2 phút thay vì 5 phút |
| D6 | `execution_skip_ttl_sec` default = 300s | Bằng signal TTL; market fail execution cũng không nên re-enrich trong cùng window |
| D7 | Lazy eviction (check khi lookup) | Đủ cho cache nhỏ, không cần background cleanup |
| D8 | Dùng `time.monotonic()` cho cả hai | Nhất quán với design cache gốc |

---

## 4. Layer 1 — Error Backoff Cache trong `EnrichmentService`

### 4.1 Cấu trúc dữ liệu

```python
self._error_backoff: dict[str, float] = {}
# key: market_id
# value: retry_allowed_at (time.monotonic())
```

### 4.2 Constructor thay đổi

```python
def __init__(
    self,
    data_gatherer: DataGatherer,
    extractor: SignalExtractor,
    publisher: Any,
    table: Any | None = None,
    event_bus: Any | None = None,
    signal_cache_ttl_sec: float = 300.0,
    error_backoff_ttl_sec: float = 120.0,   # mới
):
    ...
    self._error_backoff_ttl = max(float(error_backoff_ttl_sec), 0.0)
    self._error_backoff: dict[str, float] = {}
```

### 4.3 Thuật toán `enrich_only()` mới

```python
async def enrich_only(self, event: MarketCandidateEvent) -> EnrichedSignalEvent:
    token = _paper_market_id.set(event.market_id)
    try:
        # 1. Check signal cache (clean success)
        cached = self._get_cached_signal(event.market_id)
        if cached is not None:
            return cached

        # 2. Check error backoff (recent failure)
        if self._is_in_error_backoff(event.market_id):
            return self._make_backoff_error_event(event.market_id)

        # 3. Call pipeline
        try:
            gathered = await self.data_gatherer.gather(event)
            enriched = await self._build_enriched_event(event=event, gathered=gathered)
        except Exception:
            self._store_error_backoff(event.market_id)
            raise

        self._persist(enriched)
        self._maybe_store_cached_signal(enriched)

        # 4. Non-cacheable result → store backoff
        if not self._is_cacheable_signal(enriched):
            self._store_error_backoff(event.market_id)

        return enriched
    finally:
        _paper_market_id.reset(token)
```

### 4.4 Helper methods

```python
def _is_in_error_backoff(self, market_id: str) -> bool:
    if self._error_backoff_ttl <= 0:
        return False
    retry_at = self._error_backoff.get(market_id)
    if retry_at is None:
        return False
    if time.monotonic() >= retry_at:
        self._error_backoff.pop(market_id, None)
        return False
    return True

def _store_error_backoff(self, market_id: str) -> None:
    if self._error_backoff_ttl <= 0:
        return
    self._error_backoff[market_id] = time.monotonic() + self._error_backoff_ttl
    logger.info("enrich_only.error_backoff_stored", market_id=market_id, ttl_sec=self._error_backoff_ttl)

def _make_backoff_error_event(self, market_id: str) -> EnrichedSignalEvent:
    logger.info("enrich_only.error_backoff_hit", market_id=market_id)
    return EnrichedSignalEvent(
        market_id=market_id,
        enrichment_status="error",
        enrichment_source=None,
        agreement_ratio=None,
        confidence_score=None,
        predicted_yes_probability=None,
        source_quality=None,
        raw_payload_ref=None,
        raw_analysis=None,
        degraded=False,
        missing_sources=[],
        penalty_applied=0.0,
        fallback_used=False,
    )
```

### 4.5 Behavior matrix

| Scenario | Signal cache | Error backoff | Grok called? | Hành vi |
|----------|-------------|---------------|--------------|---------|
| Cache hit (clean success) | HIT | — | ❌ | Return cached signal |
| Error backoff active | MISS | HIT | ❌ | Return synthetic error event |
| Clean success | MISS | MISS | ✅ | Call pipeline → cache signal |
| Exception trong pipeline | MISS | MISS | ✅ (lần này) | Store backoff → re-raise |
| Degraded/fallback result | MISS | MISS | ✅ (lần này) | Store backoff → return result |

---

## 5. Layer 2 — Per-Market Execution Skip trong `LiveTradingRuntime`

### 5.1 Cấu trúc dữ liệu

```python
self._execution_skip: dict[str, float] = {}
# key: market_id
# value: skip_until (time.monotonic())
```

### 5.2 Thay đổi trong `__init__`

```python
execution_skip_ttl_sec: float = 300.0   # parameter mới, default bằng signal TTL

self._execution_skip_ttl = max(float(execution_skip_ttl_sec), 0.0)
self._execution_skip: dict[str, float] = {}
```

### 5.3 Thay đổi trong `run_cycle()` — vòng lặp for

```python
for candidate in candidates:
    if self._stop_event.is_set():
        break

    if self._tp_cancelling_market(str(candidate.market_id)):
        logger.info("live.candidate_skipped_tp_cancelling", market_id=candidate.market_id)
        continue

    # MỚI: skip market có execution failure gần đây
    if self._is_execution_skip(candidate.market_id):
        logger.info("live.candidate_skipped_execution_cooldown", market_id=candidate.market_id)
        continue

    try:
        signal = await self._enrichment_service.enrich_only(candidate)
    except Exception as exc:
        ...
        continue
    ...
    try:
        quote = await self._quote_resolver.resolve(decision)
        result = await self._trade_executor.execute_enter(decision, quote)
    except (QuoteResolutionError, Exception) as exc:
        result = ExecutionResultEvent(
            market_id=candidate.market_id,
            success=False,
            error_message=str(exc),
        )

    # MỚI: store execution skip khi fail
    if not result.success:
        self._store_execution_skip(candidate.market_id)

    ...geoblocked check giữ nguyên...
```

### 5.4 Helper methods

```python
def _is_execution_skip(self, market_id: str) -> bool:
    if self._execution_skip_ttl <= 0:
        return False
    skip_until = self._execution_skip.get(market_id)
    if skip_until is None:
        return False
    if time.monotonic() >= skip_until:
        self._execution_skip.pop(market_id, None)
        return False
    return True

def _store_execution_skip(self, market_id: str) -> None:
    if self._execution_skip_ttl <= 0:
        return
    self._execution_skip[market_id] = time.monotonic() + self._execution_skip_ttl
    logger.info("live.execution_skip_stored", market_id=market_id, ttl_sec=self._execution_skip_ttl)
```

---

## 6. Wiring — cách truyền TTL

### 6.1 `headless.py` (`_build_enrichment_service`)

```python
return EnrichmentService(
    data_gatherer=data_gatherer,
    extractor=extractor,
    publisher=_NullPublisher(),
    table=None,
    event_bus=None,
    signal_cache_ttl_sec=settings.signal_cache_ttl_sec,
    error_backoff_ttl_sec=settings.error_backoff_ttl_sec,   # mới
)
```

### 6.2 `headless.py` (`main`)

```python
runtime = LiveTradingRuntime(
    ...
    execution_skip_ttl_sec=settings.execution_skip_ttl_sec,   # mới
)
```

### 6.3 `config.py` (Settings)

```python
error_backoff_ttl_sec: float = 120.0
execution_skip_ttl_sec: float = 300.0
```

---

## 7. File map

| File | Bắt buộc | Thay đổi |
|------|----------|----------|
| `src/enrichment/enrichment_service.py` | Yes | Thêm `error_backoff_ttl_sec` param, `_error_backoff` dict, 3 helper methods, logic check trong `enrich_only()` |
| `src/live_trading/runtime.py` | Yes | Thêm `execution_skip_ttl_sec` param, `_execution_skip` dict, 2 helper methods, check trong `run_cycle()` for loop |
| `src/config.py` | Yes | Thêm `error_backoff_ttl_sec`, `execution_skip_ttl_sec` |
| `src/live_trading/headless.py` | Yes | Truyền 2 TTL mới khi khởi tạo |
| `tests/enrichment/test_enrichment_service.py` | Yes | Test cases mới cho error backoff |
| `tests/live_trading/test_runtime.py` | Yes | Test cases mới cho execution skip |

Không cần sửa:
- `src/enrichment/dual_signal_extractor.py`
- `src/enrichment/data_gatherer.py`
- `src/paper_trading/runtime.py`

---

## 8. Testing strategy

### 8.1 Tests cho Error Backoff (`EnrichmentService`)

| Test | Mục tiêu |
|------|----------|
| `test_error_backoff_set_on_exception` | Exception → backoff được store |
| `test_error_backoff_set_on_degraded_result` | Degraded result → backoff được store |
| `test_error_backoff_set_on_fallback_result` | Fallback result → backoff được store |
| `test_error_backoff_set_on_error_status` | Error status → backoff được store |
| `test_error_backoff_hit_returns_synthetic_event` | Backoff active → return error event, không gọi pipeline |
| `test_error_backoff_expires_then_retries` | Backoff hết TTL → pipeline được gọi lại |
| `test_error_backoff_disabled_when_ttl_zero` | TTL = 0 → luôn gọi pipeline |
| `test_signal_cache_not_affected_by_error_backoff` | Signal cache và error backoff độc lập nhau |
| `test_error_backoff_expired_then_clean_success_caches` | Backoff hết TTL → pipeline chạy → clean success → signal được cache, không store backoff lại |

### 8.2 Tests cho Execution Skip (`LiveTradingRuntime`)

| Test | Mục tiêu |
|------|----------|
| `test_execution_skip_stored_on_failure` | Execution fail → market vào skip dict |
| `test_execution_skip_prevents_enrichment` | Skip active → `enrich_only` không được gọi |
| `test_execution_skip_expires_then_retries` | Skip hết TTL → market được xử lý lại |
| `test_execution_skip_not_set_on_success` | Execution success → không store skip |
| `test_execution_skip_disabled_when_ttl_zero` | TTL = 0 → luôn process |

---

## 9. Assumptions

| # | Assumption |
|---|------------|
| A1 | `error_backoff` và `execution_skip` đều in-memory, không persist qua restart |
| A2 | Single-process headless runtime (không cần distributed lock) |
| A3 | `_make_backoff_error_event()` trả về event với `enrichment_status="error"` → `DecisionEngine` sẽ SKIP market này |
| A4 | Execution skip TTL bằng signal TTL (300s) là hợp lý vì cùng là "đừng thử lại market này trong window này" |

---

## 10. Non-goals

- Không persist backoff/skip state qua restart
- Không implement exponential backoff (TTL cố định là đủ)
- Không thay đổi `process()` path
- Không thêm distributed state (Redis, etc.)
- Không thay đổi `_signal_cache` semantics (chỉ clean success)

---

## 11. Known limitations

- Restart cold-start cả hai dict.
- Nếu market fail execution vì lý do tạm thời (network blip), nó sẽ bị skip trong `execution_skip_ttl_sec` giây thay vì retry ngay.
- `_make_backoff_error_event()` tạo event mới mỗi lần hit (không tốn kém vì đơn giản).

---

## 12. Implementation order

1. Sửa `src/config.py` — thêm 2 setting mới.
2. Sửa `src/enrichment/enrichment_service.py` — thêm error backoff (Layer 1).
3. Thêm tests cho Layer 1.
4. Sửa `src/live_trading/runtime.py` — thêm execution skip (Layer 2).
5. Thêm tests cho Layer 2.
6. Sửa `src/live_trading/headless.py` — wire TTL từ settings.
