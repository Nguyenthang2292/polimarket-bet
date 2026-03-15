# Grok Enrichment Service — Design Document

**Date:** 2026-03-14
**Branch:** `codex/phase2-market-ingestion`
**Status:** Design Validated — Ready for Implementation

---

## Understanding Summary

| # | Item |
|---|------|
| 1 | **What:** Grok-powered enrichment service that analyzes `MarketCandidateEvent` and produces `EnrichedSignalEvent` |
| 2 | **Why:** Augment market signals with real-time X/web sentiment before betting decision |
| 3 | **For:** Internal pipeline — downstream `ExecutionService` consumes enriched signals |
| 4 | **Constraints:** Fail-closed — no bet if `confidence_score = None` |
| 5 | **Non-goals:** No chart/image analysis, no opinion aggregation UI, no external API exposure |

---

## Assumptions

- `GROK_API_KEY` và `GEMINI_API_KEY` sẽ được thêm vào `Settings` trong `src/config.py`
- Grok API endpoint: `https://api.x.ai` (xAI public API)
- Grok live search (`search_parameters`) hỗ trợ `sources: [x, web]` — confirmed từ xAI docs
- `EnrichedSignalEvent` schema đã tồn tại trong `src/events/schemas.py`
- `SQSConsumer` / `SQSPublisher` pattern đã có sẵn từ Phase 2

---

## Architecture Overview

```
MarketCandidateEvent (SQS)
        │
        ▼
┌───────────────────┐
│  worker.py        │  SQS event loop
└────────┬──────────┘
         │
         ▼
┌───────────────────┐
│ EnrichmentService │  Orchestration
└────────┬──────────┘
         │
    ┌────┴────┐
    │         │
    ▼         ▼
MarketPrompt  GrokClient
Builder       (model list + search)
    │         │
    └────┬────┘
         │ raw_analysis (free text)
         ▼
┌───────────────────┐
│  SignalExtractor  │  Grok primary → Gemini fallback
└────────┬──────────┘
         │
         ▼
EnrichedSignalEvent (DynamoDB + SQS publish)
```

---

## File Structure

```
src/enrichment/
├── __init__.py
├── grok_client.py          # Low-level async HTTP wrapper
├── gemini_text_client.py   # Minimal text-only Gemini client (independent)
├── prompt_builder.py       # Dynamic prompt từ MarketCandidateEvent
├── signal_extractor.py     # Extraction chain: Grok primary → Gemini fallback
├── enrichment_service.py   # Orchestration
├── exceptions.py           # Error hierarchy
└── worker.py               # SQS event loop

tests/enrichment/
├── test_grok_client.py
├── test_gemini_text_client.py
├── test_prompt_builder.py
├── test_signal_extractor.py
└── test_enrichment_service.py
```

---

## Component Design

### [DONE] 1. `exceptions.py`

```python
class GrokAPIError(Exception): ...           # base

class GrokAuthError(GrokAPIError): ...       # 401/403 — không retry
class GrokModelNotFoundError(GrokAPIError): ... # 404
class GrokRateLimitError(GrokAPIError): ...  # 429 — không retry
class GrokTimeoutError(GrokAPIError): ...    # httpx.TimeoutException — retry → DLQ
class GrokServerError(GrokAPIError): ...     # 5xx — retry với backoff

class ExtractionFailedError(Exception): ... # Cả Grok lẫn Gemini đều thất bại
```

---

### [DONE] 2. `grok_client.py`

**Trách nhiệm:** Low-level async HTTP wrapper — model list, chat completions với live search.

```python
class GrokClient:
    BASE_URL = "https://api.x.ai"
    MODEL_CACHE_TTL = 3600  # 1 giờ

    def __init__(self, api_key: str, timeout: float = 15.0): ...

    async def get_model_list(self) -> list[str]:
        """GET /v1/models → sort by created desc → cache 1h"""

    async def get_latest_model(self) -> str:
        """Phần tử đầu của get_model_list()"""

    async def chat_complete(
        self,
        model: str,
        messages: list[dict],
        search_parameters: dict | None = None,
        response_format: dict | None = None,
    ) -> str:
        """POST /v1/chat/completions với retry logic"""
```

**Retry strategy:**

| Loại lỗi | Hành động |
|----------|-----------|
| `5xx` | Retry tối đa 3 lần, backoff `1s → 2s → 4s` |
| `httpx.TimeoutException` | Retry 3 lần → raise `GrokTimeoutError` |
| `429 RateLimit` | Raise ngay `GrokRateLimitError` |
| `401/403` | Raise ngay `GrokAuthError` |

---

### [DONE] 3. `gemini_text_client.py`

**Trách nhiệm:** Minimal text-only Gemini client — **độc lập**, không import từ `gemini_chart_analyzer/`.

```python
class GeminiTextClient:
    """Text-only Gemini client. No vision, no image handling."""

    def __init__(self, api_key: str, model: str = "gemini-3-flash-preview"): ...

    async def complete(self, prompt: str) -> str:
        """Single text completion — không cần model selection động"""

    def _parse_response(self, response) -> str: ...
```

**Dependencies:** chỉ cần `google-genai` package. Không có fallback chain, không có model list — đơn giản nhất có thể.

---

### [DONE] 4. `prompt_builder.py`

**Trách nhiệm:** Build dynamic prompt từ `MarketCandidateEvent` fields.

```python
class MarketPromptBuilder:

    @staticmethod
    def build_search_prompt(
        event: MarketCandidateEvent,
    ) -> tuple[list[dict], dict]:
        """
        Returns: (messages, search_parameters)
        messages: system + user role-based prompt
        search_parameters: Grok live search config
        """

    @staticmethod
    def build_extraction_prompt(raw_analysis: str) -> list[dict]:
        """
        Yêu cầu model extract JSON từ raw_analysis.
        Output: {"agreement_ratio": float, "confidence_score": float, "source_quality": float}
        """
```

**`build_search_prompt` example output:**

```python
messages = [
    {
        "role": "system",
        "content": (
            "You are a sports betting analyst. Search X and the web for "
            "recent news, expert opinions, and sentiment about this market. "
            "Analyze: "
            "1) agreement_ratio (0-1): how much public sentiment aligns with "
            f"   the market implied probability ({event.implied_prob_yes:.2%} YES). "
            "2) confidence_score (0-1): your confidence in this analysis. "
            "3) source_quality (0-1): recency and credibility of sources found."
        ),
    },
    {
        "role": "user",
        "content": (
            f"Market: {event.question}\n"
            f"Sport/Category: {event.category}\n"
            f"Resolves: {event.end_date_iso}\n"
            f"Market ID: {event.market_id}\n\n"
            "Search for latest news, injury reports, odds movements, and X sentiment. "
            "Provide a detailed analysis with your reasoning."
        ),
    },
]

search_parameters = {
    "mode": "on",
    "sources": [
        {"type": "x"},
        {"type": "web"},
    ],
    "max_search_results": 20,
    "return_citations": True,
}
```

---

### [DONE] 5. `signal_extractor.py`

**Trách nhiệm:** 2-step extraction pipeline với fallback.

```python
@dataclass
class ExtractedSignal:
    agreement_ratio: float    # 0.0 - 1.0
    confidence_score: float   # 0.0 - 1.0
    source_quality: float     # 0.0 - 1.0


class SignalExtractor:

    def __init__(
        self,
        grok_client: GrokClient,
        gemini_client: GeminiTextClient | None = None,
    ): ...

    async def extract(
        self,
        raw_analysis: str,
        model: str,
    ) -> ExtractedSignal:
        # Step 1: Grok tự extract
        try:
            result = await self._extract_with_grok(raw_analysis, model)
            if self._is_valid_signal(result):
                return ExtractedSignal(**result)
        except (GrokAPIError, ValueError, json.JSONDecodeError):
            pass

        # Step 2: Gemini fallback
        if self.gemini_client:
            try:
                result = await self._extract_with_gemini(raw_analysis)
                if self._is_valid_signal(result):
                    return ExtractedSignal(**result)
            except Exception:
                pass

        raise ExtractionFailedError("Both Grok and Gemini extraction failed")

    def _is_valid_signal(self, data: dict) -> bool:
        required = {"agreement_ratio", "confidence_score", "source_quality"}
        if not required.issubset(data.keys()):
            return False
        return all(
            isinstance(data[k], (int, float)) and 0.0 <= data[k] <= 1.0
            for k in required
        )
```

**Ambiguity detection:** Nếu `_is_valid_signal()` trả về `False` (missing keys hoặc values ngoài range 0-1) → fallback Gemini.

---

### [DONE] 6. `enrichment_service.py`

**Trách nhiệm:** Orchestrate toàn bộ pipeline, error handling, publish.

```python
class EnrichmentService:

    def __init__(
        self,
        grok_client: GrokClient,
        extractor: SignalExtractor,
        db: DynamoDBEngine,
        publisher: SQSPublisher,
    ): ...

    async def process(self, event: MarketCandidateEvent) -> EnrichedSignalEvent:
        model = await self.grok_client.get_latest_model()

        # Step 1: Grok search + free text analysis
        messages, search_params = MarketPromptBuilder.build_search_prompt(event)
        raw_analysis = await self.grok_client.chat_complete(
            model=model,
            messages=messages,
            search_parameters=search_params,
        )

        # Step 2: Extract signal numbers
        try:
            signal = await self.extractor.extract(raw_analysis, model)
            enriched = EnrichedSignalEvent(
                market_id=event.market_id,
                grok_model=model,
                grok_status="success",
                agreement_ratio=signal.agreement_ratio,
                confidence_score=signal.confidence_score,
                source_quality=signal.source_quality,
                raw_analysis=raw_analysis,
            )
        except GrokTimeoutError:
            raise  # → SQS auto-retry → DLQ sau N lần
        except ExtractionFailedError:
            # Parse error — retry không giúp ích → skip
            enriched = EnrichedSignalEvent(
                market_id=event.market_id,
                grok_model=model,
                grok_status="error",
                agreement_ratio=None,
                confidence_score=None,
                source_quality=None,
            )

        await self.db.put(enriched)
        self.publisher.publish(enriched)
        return enriched
```

---

### [DONE] 7. `worker.py`

**Trách nhiệm:** SQS event loop — mirror `ingestion/worker.py`.

```python
async def run_enrichment_cycle(
    consumer: SQSConsumer,
    service: EnrichmentService,
) -> int:
    events = consumer.receive(MarketCandidateEvent)
    processed = 0
    for event in events:
        try:
            await service.process(event)
            consumer.delete(event)
            processed += 1
        except GrokTimeoutError:
            pass  # message tự trở về SQS visibility timeout → retry
    return processed


async def run_forever(
    consumer: SQSConsumer,
    service: EnrichmentService,
    cycle_seconds: int = 30,
) -> None:
    while True:
        count = await run_enrichment_cycle(consumer, service)
        logger.info("enrichment_cycle", processed=count)
        await asyncio.sleep(cycle_seconds)
```

---

## Error Handling Matrix

| Lỗi | Behavior | Lý do |
|-----|----------|-------|
| `GrokTimeoutError` | Raise → SQS retry → DLQ | Transient, có thể tự hồi phục |
| `GrokRateLimitError` | Raise → SQS retry | Rate limit sẽ tự reset |
| `GrokAuthError` | Log critical + raise | Cần human intervention |
| `ExtractionFailedError` | Publish `status=error`, skip | Retry không giải quyết parse error |
| `GrokServerError` (5xx) | Retry 3x trong client | Transient server error |

---

## [DONE] Config Changes Required

Thêm vào `src/config.py` `Settings`:

```python
grok_api_key: str
grok_timeout: float = 15.0
grok_max_retries: int = 3
grok_search_max_results: int = 20

gemini_text_api_key: str              # có thể dùng chung với Gemini chart key
gemini_text_model: str = "gemini-3-flash-preview"
```

Thêm vào `.env.example`:
```
GROK_API_KEY=your-xai-api-key
GEMINI_TEXT_API_KEY=your-gemini-api-key
```

---

## Decision Log

| # | Quyết định | Alternatives | Lý do chọn |
|---|-----------|-------------|-----------|
| 1 | **Approach A (Layered)** | Monolithic, Protocol-first | Nhất quán với codebase, tách biệt responsibility rõ, không over-engineer |
| 2 | **Grok built-in live search** (`search_parameters`) | Tool use / function calling / prompt-only | Đơn giản nhất, không cần define tools, Grok tự quyết search |
| 3 | **2-step extraction: Grok primary → Gemini fallback** | Grok-only, parallel consensus | Balance giữa cost và robustness |
| 4 | **`GeminiTextClient` độc lập** | Reuse `gemini_chart_analyzer` | Tránh coupling với external module; YAGNI |
| 5 | **Timeout → SQS retry / Parse error → `status=error`** | DLQ cho tất cả / retry tất cả | Retry storm tránh được với parse error; timeout có thể tự hồi phục |
| 6 | **Model selection: API list → sort newest → fallback chain** | Hardcode model name | Tự động cập nhật khi xAI release model mới |

---

## Implementation Order

1. [DONE] `exceptions.py`
2. [DONE] `grok_client.py` + unit tests
3. [DONE] `gemini_text_client.py` + unit tests
4. [DONE] `prompt_builder.py` + unit tests
5. [DONE] `signal_extractor.py` + unit tests
6. [DONE] `enrichment_service.py` + integration tests
7. [DONE] `worker.py`
8. [DONE] Config changes (`src/config.py`, `.env.example`)
