# DualSignalExtractor — Implementation-Aligned Spec

**Ngày:** 2026-04-27  
**Scope:** `src/enrichment/` — Phase 2 extraction pipeline  
**Status:** Implemented in repo; spec synced to current code and current limitations

---

## 1. Bối cảnh

Phase 2 gốc (`SignalExtractor`) dùng Gemini cho cả synthesis lẫn extraction:

```text
extract(gathered_data, event)
    ├─ [Gemini call 1] synthesis_prompt  -> narrative
    └─ [Gemini call 2] extraction_prompt -> JSON signal
```

`DualSignalExtractor` bổ sung một pipeline Grok độc lập, chạy song song với pipeline Gemini, rồi merge hai kết quả bằng disagreement penalty để giảm false positive và tránh phụ thuộc vào một model duy nhất.

---

## 2. Current Decisions

| Mục | Quyết định hiện tại |
|-----|----------------------|
| Combine method | A4 — disagreement penalty liên tục |
| Grok input | Fully independent: Grok tự search, tự synthesis, tự extraction |
| Execution | `asyncio.gather(..., return_exceptions=True)` |
| Grok fail | Graceful degrade về Gemini-only nếu Grok raise exception |
| Timeout policy | Có per-branch timeout Grok (`asyncio.wait_for`), default 45s; timeout thì degrade về Gemini-only |
| Phase 1 interaction | Luôn gọi Grok Phase 2, bất kể `DataGatherer` phase 1 dùng nguồn gì |
| Grok Phase 2 prompt | Reuse `MarketPromptBuilder.build_search_prompt(...)` |
| Integration scope | Headless runtime + tương thích telemetry contract của `EnrichmentService` (qua proxy `gemini_client`) |

**Non-goals hiện tại**
- Không thay đổi `DataGatherer` phase 1
- Không đổi public contract của `SignalExtractor`
- Không persist Grok signal riêng
- Không refactor `EnrichmentService` telemetry layer

---

## 3. Architecture

### 3.0 Phase 1 — `gather(event)`: Gemini Google Search với Round-Robin API Keys

Phase 1 không thay đổi (`DataGatherer` giữ nguyên), nhưng cần ghi chú rõ cơ chế Gemini đang dùng:

**Khi `.env` có nhiều keys** (`GEMINI_API_KEYS=key1,key2,...`), `headless.py` tự động tạo `RotatingGeminiClient` thay vì `GeminiTextClient`. `DataGatherer` nhận client này qua constructor injection và không cần biết sự khác biệt.

`RotatingGeminiClient.complete_with_search()` dùng **hedged racing**:

```
_try_gemini_search(event)
    │
    └─ gemini_client.complete_with_search(prompt)
           │
           ├─ [Key 1] start immediately
           │     ↓ (sau 5 giây nếu chưa xong)
           ├─ [Key 2] start thêm
           │
           ├─ Key nào trả về trước → lấy kết quả đó
           └─ Huỷ task còn lại → trả narrative
```

`complete()` (dùng trong Phase 2 Gemini extraction) dùng **pure round-robin** — mỗi lần gọi chọn key tiếp theo theo vòng.

**Cấu hình trong `.env`:**
```
GEMINI_API_KEYS=key1,key2,key3   # nhiều keys → RotatingGeminiClient
GEMINI_TEXT_API_KEY=key1          # 1 key     → GeminiTextClient thông thường
```

**Non-goal:** Không thiết kế thêm gì ở Phase 1 — đây là behaviour đã có, được document lại để rõ ràng.

---

### 3.1 Tổng quan

```text
EnrichmentService.enrich_only(candidate)
    |
    +- data_gatherer.gather(candidate)
    |
    \- extractor.extract(gathered_data, event)   <- DualSignalExtractor
           |
           +- asyncio.gather(
           |    gemini_extractor.extract(gathered_data, event)
           |    _grok_extract(event)
           |    return_exceptions=True
           |  )
           |
           +- Gemini raise -> re-raise
           +- Grok raise   -> log warning, return Gemini signal unchanged
           |
           \- both succeed -> _merge(gemini_signal, grok_signal)
```

### 3.2 Grok Phase 2 pipeline

```text
_grok_extract(event):
    1. model = await grok_client.get_latest_model()
    2. messages, tools = MarketPromptBuilder.build_search_prompt(event, max_results=N)
    3. narrative = await grok_client.chat_complete_with_tools(model, messages, tools)
    4. extraction_messages = MarketPromptBuilder.build_extraction_prompt(narrative)
    5. raw_json = await grok_client.chat_complete(model, extraction_messages)
    6. parsed = SignalExtractor._parse_signal_payload(raw_json)
    7. validate with SignalExtractor._is_valid_signal(parsed)
    8. return ExtractedSignal(**parsed)
```

### 3.3 Parser reuse contract

Parser contract hiện tại đã được chuẩn hoá:

- `_parse_signal_payload(...)` là `@staticmethod` trên `SignalExtractor`
- `_is_valid_signal(...)` cũng là static method và đều được gọi qua class:

```python
parsed = SignalExtractor._parse_signal_payload(raw_json)
SignalExtractor._is_valid_signal(parsed)
```

---

## 4. Merge Logic

### 4.1 Penalty scale

```python
delta = abs(gemini.predicted_yes_probability - grok.predicted_yes_probability)

if delta < 0.10:
    penalty = 0.00
elif delta < 0.20:
    penalty = 0.05
elif delta < 0.35:
    penalty = 0.15
else:
    penalty = 0.25
```

### 4.2 Weights

```python
gw = gemini.source_quality
rw = grok.source_quality
total = gw + rw

if total == 0.0:
    gw = rw = 0.5
else:
    gw = gw / total
    rw = rw / total
```

### 4.3 Field formulas

| Field | Formula hiện tại |
|-------|------------------|
| `predicted_yes_probability` | simple average `(g + r) / 2` |
| `agreement_ratio` | weighted average `gw * g.agreement_ratio + rw * r.agreement_ratio` |
| `source_quality` | weighted average `gw * g.source_quality + rw * r.source_quality` |
| `confidence_score` | weighted average confidence trừ penalty, clamp về `[0.05, 0.99]` |

### 4.4 Semantic clarification

Để tránh hiểu sai:

- `predicted_yes_probability` là merged estimate của hai model
- `agreement_ratio` trong implementation hiện tại **không phải** “cross-model consensus score”
- `agreement_ratio` hiện tại chỉ là merged support metric từ hai extractor
- tín hiệu bất đồng giữa Gemini và Grok được encode riêng qua `delta` và `penalty`, không nằm trực tiếp trong field `agreement_ratio`

Diễn giải hợp lý nhất cho hệ hiện tại là:

- `agreement_ratio`: mức độ support tổng hợp của evidence theo hai extractor
- `confidence_score`: mức tin cậy cuối cùng sau khi trừ penalty do model disagreement

Nếu sau này cần explicit consensus metric, nên thêm field mới như `consensus_score = 1 - delta` thay vì overload `agreement_ratio`.

---

## 5. File Map

| File | Trạng thái hiện tại | Trách nhiệm |
|------|---------------------|-------------|
| `src/enrichment/dual_signal_extractor.py` | Đã có | Parallel Gemini + Grok extraction, merge, Grok degrade |
| `src/enrichment/signal_extractor.py` | Giữ nguyên | Gemini synthesis + extraction + parser |
| `src/live_trading/headless.py` | Đã dùng | Build `DualSignalExtractor` trong headless enrichment service |
| `tests/enrichment/test_dual_signal_extractor.py` | Đã có | Unit tests cho merge/degrade/path order |

---

## 6. Interface Contract

### 6.1 Minimal extractor contract

`DualSignalExtractor` tương thích functional path của `EnrichmentService` vì implement:

```python
async def extract(
    self,
    gathered_data: GatheredData,
    event: MarketCandidateEvent,
) -> ExtractedSignal: ...
```

### 6.2 Telemetry compatibility

`EnrichmentService` có telemetry wiring dựa vào `extractor.gemini_client` khi `event_bus is not None`.

`DualSignalExtractor` hiện đã expose proxy property:

```python
@property
def gemini_client(self):
    return self._gemini.gemini_client

@gemini_client.setter
def gemini_client(self, client) -> None:
    self._gemini.gemini_client = client
```

Kết quả: extractor dùng được cho cả headless path lẫn paper/event-bus path mà không cần refactor thêm ở `EnrichmentService`.

---

## 7. Current Code Skeleton

```python
class DualSignalExtractor:
    def __init__(
        self,
        gemini_extractor: SignalExtractor,
        grok_client: GrokClient,
        grok_search_max_results: int = 20,
    ) -> None:
        self._gemini = gemini_extractor
        self._grok_client = grok_client
        self._grok_search_max_results = grok_search_max_results

    async def extract(
        self,
        gathered_data: GatheredData,
        event: MarketCandidateEvent,
    ) -> ExtractedSignal:
        gemini_result, grok_result = await asyncio.gather(
            self._gemini.extract(gathered_data, event),
            self._grok_extract(event),
            return_exceptions=True,
        )
        if isinstance(gemini_result, BaseException):
            raise gemini_result
        if isinstance(grok_result, BaseException):
            logger.warning("dual_extractor.grok_failed", error=str(grok_result))
            return gemini_result
        return _merge(gemini_result, grok_result)

    async def _grok_extract(self, event: MarketCandidateEvent) -> ExtractedSignal:
        model = await self._grok_client.get_latest_model()
        messages, tools = MarketPromptBuilder.build_search_prompt(
            event=event,
            max_search_results=self._grok_search_max_results,
        )
        narrative = await self._grok_client.chat_complete_with_tools(
            model=model,
            messages=messages,
            tools=tools,
        )
        extraction_messages = MarketPromptBuilder.build_extraction_prompt(narrative)
        raw_json = await self._grok_client.chat_complete(
            model=model,
            messages=extraction_messages,
        )
        parsed = SignalExtractor._parse_signal_payload(raw_json)
        if not SignalExtractor._is_valid_signal(parsed):
            raise ExtractionFailedError("Grok extraction returned invalid signal values")
        return ExtractedSignal(**parsed)
```

---

## 8. Headless Integration

`src/live_trading/headless.py` build toàn bộ pipeline như sau:

```python
# Phase 1 client: tự động dùng RotatingGeminiClient khi có nhiều keys
gemini_client = (
    RotatingGeminiClient.from_key_string(key_string, model=settings.gemini_text_model)
    if "," in key_string
    else GeminiTextClient(api_key=key_string, model=settings.gemini_text_model)
)

# Phase 1: DataGatherer nhận gemini_client (có thể là Rotating hoặc single)
data_gatherer = DataGatherer(gemini_client=gemini_client, ...)

# Phase 2: DualSignalExtractor
gemini_extractor = SignalExtractor(gemini_client=gemini_client)
extractor = DualSignalExtractor(
    gemini_extractor=gemini_extractor,
    grok_client=grok_client,
    grok_search_max_results=settings.grok_search_max_results,
)
return EnrichmentService(
    data_gatherer=data_gatherer,
    extractor=extractor,
    ...
)
```

**Ghi chú quan trọng — Phase 1 round-robin:**
- `gemini_client` ở Phase 1 là **cùng một instance** được truyền vào cả `DataGatherer` lẫn `SignalExtractor`
- Khi `GEMINI_API_KEYS=key1,key2,key3`, hedged racing tự động kích hoạt cho mọi `complete_with_search()` call trong Phase 1
- Phase 2 Gemini extraction (`complete()`) dùng pure round-robin từ cùng instance đó

---

## 9. Testing Strategy

| Test | Behaviour được khoá |
|------|----------------------|
| `test_both_succeed_no_penalty` | delta < 0.10 -> penalty = 0 |
| `test_both_succeed_medium_penalty` | 0.10 <= delta < 0.20 -> penalty = 0.05 |
| `test_both_succeed_max_penalty` | delta >= 0.35 -> penalty = 0.25 |
| `test_grok_fail_returns_gemini_unchanged` | Grok raise -> trả Gemini signal nguyên xi |
| `test_gemini_fail_reraises` | Gemini raise -> re-raise |
| `test_grok_extract_pipeline_order` | `chat_complete_with_tools` rồi `chat_complete` |
| `test_merge_weighted_by_source_quality` | source có quality cao hơn có trọng số lớn hơn |
| `test_confidence_floor_at_0_05` | confidence không xuống dưới 0.05 |
| `test_both_run_in_parallel` | cả hai branch được tạo qua `asyncio.gather` |
| `test_grok_timeout_returns_gemini_unchanged` | timeout branch Grok -> degrade về Gemini-only |
| `test_grok_extract_uses_static_parser_contract` | parser dùng static contract, không phụ thuộc `_gemini._parse_signal_payload` |
| `test_process_with_dual_extractor_is_event_bus_telemetry_compatible` | `EnrichmentService(event_bus=...)` hoạt động với `DualSignalExtractor` |

---

## 10. Known Limitations

Các hardening chính đã hoàn tất (timeout degrade, parser contract, telemetry compatibility).

Hạn chế còn lại ở mức tuning:

- Timeout 45s hiện là default trong class; nếu muốn runtime-level config thống nhất, có thể expose thêm setting riêng.
- Merge hiện chưa publish explicit `consensus_score`; disagreement mới phản ánh gián tiếp qua penalty.

---

## 11. Recommended Next Hardening

1. Đưa `grok_extract_timeout_sec` ra config runtime (`Settings`) để tune theo môi trường.
2. Nếu cần phân tích sâu disagreement, thêm field `consensus_score` riêng trong payload/event schema.
3. Cân nhắc metrics riêng cho `dual_extractor.grok_timeout` để theo dõi SLO chất lượng enrichment.

---

## 12. Decision Log

| # | Quyết định | Ghi chú |
|---|-----------|---------|
| 1 | Wrapper `DualSignalExtractor` thay vì sửa `SignalExtractor` | Giữ nguyên Gemini path cũ |
| 2 | Merge bằng disagreement penalty | Không thêm binary veto |
| 3 | Grok independent pipeline | Cross-validation thực sự |
| 4 | Parallel extraction bằng `asyncio.gather` | Latency tốt hơn sequential |
| 5 | Headless-first integration | Khớp runtime hiện tại |
| 6 | Parser reuse qua instance Gemini extractor | Khớp repo hiện tại, nhưng là technical coupling |
