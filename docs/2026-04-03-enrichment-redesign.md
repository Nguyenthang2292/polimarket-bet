# Enrichment Pipeline Redesign — Giảm chi phí Grok API

**Ngày:** 2026-04-03
**Trạng thái:** Đã xác nhận, sẵn sàng implement

---

## Tóm tắt

Thiết kế lại `EnrichmentService` để thay Grok làm primary API, giữ Grok chỉ làm fallback
khi SerpAPI hết quota. Gemini đảm nhiệm toàn bộ signal extraction (Task B).

### Luồng mới

```
Task A — Data Gathering:
  SerpAPI (primary) ──429/quota──► Grok web search (≤3/giờ) ──fail──► pytrends only

Task A (luôn chạy song song):
  pytrends ──────────────────────────────────────────────────────────► trend context

Task B — Signal Extraction (thay thế hoàn toàn Grok):
  Gemini call #1: SerpAPI snippets + pytrends data → narrative analysis
  Gemini call #2: narrative → JSON {agreement_ratio, confidence_score, source_quality}
```

---

## Decision Log

| # | Quyết định | Lý do |
|---|-----------|-------|
| 1 | SerpAPI quota → reactive (bắt lỗi 429) | Đơn giản, không cần state tracking |
| 2 | Gemini 2 calls (không phải 1) | Narrative synthesis là quan trọng, tách riêng để kiểm soát |
| 3 | Task B → Gemini thay Grok | Giảm chi phí Grok token |
| 4 | Grok → fallback web search, không xoá | Insurance khi SerpAPI hết quota 250/tháng |
| 5 | pytrends → dual role (supplement + last resort) | Tận dụng module có sẵn, zero cost |
| 6 | `EnrichedSignalEvent.grok_status` → đổi tên thành `enrichment_status` | Không còn tied to Grok |

---

## Assumptions

- `SERPAPI_API_KEY` sẽ được thêm vào `.env` / `config.py`
- Gemini client (`GeminiTextClient`) đã có và hoạt động — chỉ thêm method mới
- pytrends alpha mode dùng nếu có `GOOGLE_TRENDS_ALPHA_API_KEY`, ngược lại non-alpha
- `GROK_API_KEY` vẫn giữ trong config (Grok là fallback, không bị xoá)
- SerpAPI dùng endpoint `GET /search` với `tbm=nws` (Google News) + organic results

---

## To-do Tasks

### Phase 1 — Exceptions & Config

- [ ] **1.1** `src/enrichment/exceptions.py`
  Thêm exceptions mới:
  ```python
  class SerpAPIError(Exception): ...
  class SerpAPIQuotaError(SerpAPIError): ...   # HTTP 429 / quota exceeded
  class SerpAPIAuthError(SerpAPIError): ...    # HTTP 401/403
  class DataGatheringError(Exception): ...     # tất cả sources đều thất bại
  ```

- [ ] **1.2** `src/config.py`
  Thêm settings:
  ```python
  SERPAPI_API_KEY: str = ""
  SERPAPI_MAX_RESULTS: int = 10          # số kết quả mỗi search
  SERPAPI_TIMEOUT: float = 10.0
  ```

---

### Phase 2 — SerpApiClient (file mới)

- [ ] **2.1** Tạo `src/enrichment/serp_client.py`

  **Class `SerpApiClient`:**
  ```python
  class SerpApiClient:
      BASE_URL = "https://serpapi.com/search"

      def __init__(self, api_key: str, max_results: int = 10, timeout: float = 10.0)

      async def search_news(self, query: str) -> list[SerpResult]
      # Gọi GET /search?q=query&tbm=nws&api_key=...&num=max_results
      # Raise SerpAPIQuotaError nếu HTTP 429 hoặc body chứa "Your account has run out"
      # Raise SerpAPIAuthError nếu HTTP 401/403
      # Raise SerpAPIError cho các lỗi khác
  ```

  **Dataclass `SerpResult`:**
  ```python
  @dataclass(frozen=True)
  class SerpResult:
      title: str
      snippet: str
      source: str
      link: str
      published_date: str | None
  ```

  **Logic parse response:**
  - Lấy `news_results[]` trước, nếu rỗng lấy `organic_results[]`
  - Map mỗi item thành `SerpResult`
  - Trả về `list[SerpResult]` (có thể rỗng, không raise)

---

### Phase 3 — PyTrendsAdapter (file mới)

- [ ] **3.1** Tạo `src/enrichment/pytrends_adapter.py`

  **Class `PyTrendsAdapter`:**
  ```python
  class PyTrendsAdapter:
      def __init__(self, mode: str = "auto", alpha_api_key: str = "", alpha_bearer_token: str = "")

      async def get_trend_context(self, keywords: list[str], timeframe: str = "today 3-m") -> TrendContext
      # Dùng asyncio.to_thread() vì pytrends là sync
      # Gọi TrendReq.build_payload() rồi interest_over_time()
      # Không bao giờ raise — trả về TrendContext rỗng nếu lỗi (log warning)
  ```

  **Dataclass `TrendContext`:**
  ```python
  @dataclass(frozen=True)
  class TrendContext:
      keywords: list[str]
      summary: str          # text mô tả trend, sẵn sàng đưa vào prompt
      is_empty: bool        # True nếu pytrends thất bại hoặc không có data
  ```

  **Logic build `summary`:**
  - Nếu DataFrame rỗng → `is_empty=True`, `summary="No trend data available."`
  - Nếu có data → format:
    `"Google Trends (last 3 months): {keyword} — peak {max_val} at {peak_date}, current {last_val}"`

---

### Phase 4 — DataGatherer (file mới)

- [ ] **4.1** Tạo `src/enrichment/data_gatherer.py`

  **Class `DataGatherer`:**
  ```python
  class DataGatherer:
      def __init__(
          self,
          serp_client: SerpApiClient,
          grok_client: GrokClient,            # fallback
          pytrends_adapter: PyTrendsAdapter,   # supplement + last resort
          grok_search_max_results: int = 20,
      )

      async def gather(self, event: MarketCandidateEvent) -> GatheredData
  ```

  **Dataclass `GatheredData`:**
  ```python
  @dataclass(frozen=True)
  class GatheredData:
      serp_results: list[SerpResult]          # rỗng nếu không dùng SerpAPI
      grok_narrative: str | None              # None nếu không dùng Grok
      trend_context: TrendContext
      source_used: Literal["serp", "grok", "pytrends_only"]
  ```

  **Logic `gather()`:**
  ```
  1. Chạy song song:
     - pytrends_adapter.get_trend_context(keywords)   ← luôn chạy, không block
     - serp_client.search_news(query)                  ← primary

  2. Nếu SerpAPI thành công:
     source_used = "serp"
     return GatheredData(serp_results=results, grok_narrative=None, trend_context, source_used)

  3. Nếu SerpAPIQuotaError:
     log warning "SerpAPI quota exhausted, falling back to Grok"
     try:
         grok_narrative = await grok_client.chat_complete_with_tools(...)
         source_used = "grok"
         return GatheredData(serp_results=[], grok_narrative, trend_context, source_used)
     except (GrokRateLimitError, GrokAPIError):
         log warning "Grok fallback failed, using pytrends only"

  4. Last resort:
     if not trend_context.is_empty:
         source_used = "pytrends_only"
         return GatheredData(serp_results=[], grok_narrative=None, trend_context, source_used)

  5. raise DataGatheringError("All sources failed")
  ```

  **Helper `_build_search_query(event)`:**
  - `f"{event.sport} {event.market_id}"`  — hoặc dùng field phù hợp từ `MarketCandidateEvent`

---

### Phase 5 — Prompts (sửa file hiện có)

- [ ] **5.1** `src/enrichment/prompt_builder.py` — Thêm method `build_synthesis_prompt`

  ```python
  @staticmethod
  def build_synthesis_prompt(
      event: MarketCandidateEvent,
      serp_results: list[SerpResult],
      trend_context: TrendContext,
      grok_narrative: str | None,
  ) -> str:
      """Prompt cho Gemini Call #1: tổng hợp raw data → narrative analysis."""
  ```

  **Logic:**
  - Nếu `grok_narrative` có (source = "grok") → dùng narrative đó trực tiếp làm input,
    chỉ thêm trend context
  - Nếu `serp_results` có → format snippets thành numbered list, thêm trend context
  - Nếu chỉ có trend → dùng trend data làm sole input
  - Prompt yêu cầu Gemini phân tích: injury updates, crowd sentiment, implied prob vs reality

  **Ví dụ format SerpAPI snippets:**
  ```
  [1] {title} ({source}, {published_date})
  {snippet}

  [2] ...
  ```

- [ ] **5.2** `src/enrichment/prompt_builder.py` — Giữ nguyên `build_extraction_prompt`
  (đã tương thích với Gemini, không cần sửa)

- [ ] **5.3** `src/enrichment/prompt_builder.py` — Xoá / deprecate `build_search_prompt`
  (chỉ dùng cho Grok Agent Tools API, không còn là primary)
  → Giữ lại nhưng đánh dấu `# Used by DataGatherer Grok fallback only`

---

### Phase 6 — SignalExtractor (sửa file hiện có)

- [ ] **6.1** `src/enrichment/signal_extractor.py` — Thay Grok bằng Gemini

  **Signature mới:**
  ```python
  class SignalExtractor:
      def __init__(self, gemini_client: GeminiTextClient)
      # Xoá grok_client khỏi constructor

      async def extract(self, gathered_data: GatheredData, event: MarketCandidateEvent) -> ExtractedSignal
  ```

  **Logic mới:**
  ```
  1. narrative = await gemini_client.complete(
         MarketPromptBuilder.build_synthesis_prompt(event, gathered_data)
     )

  2. json_payload = await gemini_client.complete(
         MarketPromptBuilder.build_extraction_prompt(narrative)
     )

  3. return _parse_signal_payload(json_payload)  ← giữ nguyên parse logic
  ```

  **Xoá:** `_extract_with_grok()`, `_extract_with_gemini()` (merge thành flow trực tiếp)

---

### Phase 7 — EnrichedSignalEvent (sửa schemas)

- [ ] **7.1** `src/events/schemas.py`
  Đổi tên fields trong `EnrichedSignalEvent`:
  ```python
  # Cũ → Mới
  grok_status: str  →  enrichment_status: str   # "success" | "error"
  grok_model: str   →  enrichment_source: str   # "serp", "grok", "pytrends_only"
  ```
  > **Lưu ý:** Kiểm tra tất cả nơi dùng `grok_status` / `grok_model` để cập nhật.

---

### Phase 8 — EnrichmentService (sửa file hiện có)

- [ ] **8.1** `src/enrichment/enrichment_service.py` — Refactor constructor

  ```python
  class EnrichmentService:
      def __init__(
          self,
          data_gatherer: DataGatherer,      # mới — thay grok_client
          extractor: SignalExtractor,        # giữ, nhưng constructor đã đổi
          publisher: SQSPublisher,
          table: Any | None = None,
          event_bus: Any | None = None,
      )
  ```

- [ ] **8.2** `src/enrichment/enrichment_service.py` — Sửa `process()` và `enrich_only()`

  ```python
  # Thay:
  model = await self.grok_client.get_latest_model()
  messages, tools = MarketPromptBuilder.build_search_prompt(...)
  raw_analysis = await self.grok_client.chat_complete_with_tools(...)
  signal = await self.extractor.extract(raw_analysis, model)

  # Thành:
  gathered = await self.data_gatherer.gather(event)
  signal = await self.extractor.extract(gathered, event)
  ```

- [ ] **8.3** `src/enrichment/enrichment_service.py`
  Cập nhật `EnrichedSignalEvent(...)` dùng field mới:
  ```python
  enrichment_status="success",
  enrichment_source=gathered.source_used,
  ```

- [ ] **8.4** `src/enrichment/enrichment_service.py`
  Cập nhật `_PaperApiTelemetryClient` — đổi tên api từ `"grok"` → `"data_gatherer"`
  Thêm telemetry cho `gemini` synthesis call nếu cần.

---

### Phase 9 — Worker & Config (wire everything)

- [ ] **9.1** `src/enrichment/worker.py` — Cập nhật factory/init

  ```python
  # Khởi tạo SerpApiClient
  serp_client = SerpApiClient(
      api_key=settings.SERPAPI_API_KEY,
      max_results=settings.SERPAPI_MAX_RESULTS,
      timeout=settings.SERPAPI_TIMEOUT,
  )

  # Khởi tạo PyTrendsAdapter
  pytrends_adapter = PyTrendsAdapter(
      alpha_api_key=settings.GOOGLE_TRENDS_ALPHA_API_KEY,
      alpha_bearer_token=settings.GOOGLE_TRENDS_ALPHA_BEARER_TOKEN,
  )

  # Khởi tạo DataGatherer
  data_gatherer = DataGatherer(
      serp_client=serp_client,
      grok_client=grok_client,          # giữ nguyên, dùng làm fallback
      pytrends_adapter=pytrends_adapter,
  )

  # SignalExtractor chỉ cần Gemini
  extractor = SignalExtractor(gemini_client=gemini_client)

  # EnrichmentService dùng DataGatherer
  service = EnrichmentService(data_gatherer=data_gatherer, extractor=extractor, ...)
  ```

- [ ] **9.2** `.env.example`
  Thêm:
  ```
  SERPAPI_API_KEY=your_serpapi_key_here
  SERPAPI_MAX_RESULTS=10
  SERPAPI_TIMEOUT=10.0
  ```

---

### Phase 10 — Tests

- [ ] **10.1** `tests/enrichment/test_serp_client.py`
  - Test `search_news()` trả về `list[SerpResult]` đúng format
  - Test raise `SerpAPIQuotaError` khi HTTP 429
  - Test parse `news_results` ưu tiên hơn `organic_results`

- [ ] **10.2** `tests/enrichment/test_pytrends_adapter.py`
  - Test trả về `TrendContext(is_empty=True)` khi pytrends raise exception
  - Test `summary` format đúng khi có data

- [ ] **10.3** `tests/enrichment/test_data_gatherer.py`
  - Test flow happy path: SerpAPI thành công → `source_used="serp"`
  - Test flow SerpAPI quota → Grok thành công → `source_used="grok"`
  - Test flow SerpAPI quota + Grok fail → pytrends only → `source_used="pytrends_only"`
  - Test flow tất cả fail → raise `DataGatheringError`
  - Test pytrends luôn chạy song song (dùng `asyncio.gather`)

- [ ] **10.4** `tests/enrichment/test_signal_extractor.py`
  - Test Gemini call #1 (synthesis) → narrative string
  - Test Gemini call #2 (extraction) → `ExtractedSignal` đúng
  - Test raise `ExtractionFailedError` khi Gemini trả JSON invalid

- [ ] **10.5** `tests/enrichment/test_prompt_builder.py`
  - Test `build_synthesis_prompt` với serp_results
  - Test `build_synthesis_prompt` với grok_narrative (fallback path)
  - Test `build_synthesis_prompt` với trend only (last resort path)

---

## Danh sách files thay đổi

| File | Hành động |
|------|-----------|
| `src/enrichment/exceptions.py` | Thêm `SerpAPIError`, `SerpAPIQuotaError`, `DataGatheringError` |
| `src/config.py` | Thêm `SERPAPI_API_KEY`, `SERPAPI_MAX_RESULTS`, `SERPAPI_TIMEOUT` |
| `src/enrichment/serp_client.py` | **Tạo mới** |
| `src/enrichment/pytrends_adapter.py` | **Tạo mới** |
| `src/enrichment/data_gatherer.py` | **Tạo mới** |
| `src/enrichment/prompt_builder.py` | Thêm `build_synthesis_prompt`, deprecate `build_search_prompt` |
| `src/enrichment/signal_extractor.py` | Xoá Grok, dùng Gemini 2 calls |
| `src/events/schemas.py` | Đổi tên `grok_status` → `enrichment_status`, `grok_model` → `enrichment_source` |
| `src/enrichment/enrichment_service.py` | Dùng `DataGatherer` thay `GrokClient` direct |
| `src/enrichment/worker.py` | Wire toàn bộ dependencies mới |
| `.env.example` | Thêm `SERPAPI_API_KEY` |
| `src/enrichment/grok_client.py` | **Không đổi** — giữ nguyên làm fallback |
| `src/enrichment/gemini_text_client.py` | **Không đổi** — đã tương thích |

---

## Thứ tự implement đề xuất

```
Phase 1 (Exceptions + Config)
    ↓
Phase 2 (SerpApiClient)  ←── test độc lập ngay
    ↓
Phase 3 (PyTrendsAdapter) ←── test độc lập ngay
    ↓
Phase 4 (DataGatherer) ←── test với mock clients
    ↓
Phase 5 + 6 (Prompts + SignalExtractor) ←── test với mock Gemini
    ↓
Phase 7 (Schemas)
    ↓
Phase 8 + 9 (EnrichmentService + Worker) ←── integration test
    ↓
Phase 10 (Tests hoàn chỉnh)
```
