# Tắt Grok & Chuyển sang DeepSeek API

**Ngày:** 2026-05-12  
**Branch:** main (từ commit `203fbe8`)  
**Phạm vi:** `src/live_trading/` và `src/hermes_orchestrator/`

---

## Mục tiêu

1. Tắt hoàn toàn Grok (xAI) khỏi `src/live_trading`
2. Dùng DeepSeek API làm provider chính cho toàn bộ `src/live_trading` và `src/hermes_orchestrator`

---

## Tổng quan kiến trúc trước khi thay đổi

```
live_trading (headless mode)
├── DataGatherer:      SerpAPI → Grok (fallback search) → Gemini search → PyTrends
├── DualSignalExtractor: GeminiExtractor (DeepSeek→Gemini) + Grok extraction
└── SentimentService:  Twitter/Reddit/RSS → DeepSeek→Gemini extractor

live_trading (default/non-headless)
├── DataGatherer:      SerpAPI → Grok → PyTrends
└── DualSignalExtractor: GeminiExtractor + Grok extraction

hermes_orchestrator
├── Reasoner Primary:  DeepSeekReasoner
└── Reasoner Fallback: GeminiReasoner (nếu có GEMINI_TEXT_API_KEY)
```

## Kiến trúc sau khi thay đổi

```
live_trading (headless mode)
├── DataGatherer:      SerpAPI → Gemini search (DeepSeek→Gemini) → PyTrends  [Grok removed]
├── DualSignalExtractor: GeminiExtractor (DeepSeek→Gemini) only             [Grok removed]
└── SentimentService:  không thay đổi

live_trading (default/non-headless)
├── DataGatherer:      SerpAPI → PyTrends  [Grok removed]
└── DualSignalExtractor: DeepSeek→Gemini extractor only                     [Grok removed, DeepSeek primary]

hermes_orchestrator
└── Reasoner: DeepSeekReasoner only                                          [Gemini fallback removed]
```

---

## Chi tiết thay đổi từng file

### 1. `src/live_trading/headless_mod/builders.py`

**Xóa imports:**

- `_resolve_grok_extract_timeout_sec` (từ headless_mod/config)
- `_use_headless_grok` (từ headless_mod/config)
- `GrokClient` (từ enrichment)
- `GrokWebClient` (từ enrichment)
- `GrokLike` (từ enrichment.protocols)

**Xóa logic khởi tạo Grok client** (~30 dòng):

- Không còn `grok_api_client = GrokClient(...)` cho API mode
- Không còn `GrokWebClient(...)` cho headless/browser mode

**Cập nhật truyền tham số:**

```python
# Trước
DataGatherer(grok_client=cast(GrokLike, grok_client), grok_fallback_fail_fast=_use_headless_grok())
DualSignalExtractor(grok_client=cast(GrokLike, grok_client), grok_extract_timeout_sec=_resolve_grok_extract_timeout_sec())

# Sau
DataGatherer(grok_client=None, grok_fallback_fail_fast=False)
DualSignalExtractor(grok_client=None, grok_extract_timeout_sec=None)
```

---

### 2. `src/live_trading/headless_mod/config.py`

**Xóa section "Grok mode validation" trong `_validate_env()`:**

```python
# Đã xóa toàn bộ block này:
# 2. Grok mode validation
use_grok_web = _use_headless_grok()
grok_fallback = _grok_api_fallback_enabled()
grok_api_key = str(os.getenv("GROK_API_KEY", "")).strip()

if not use_grok_web:
    if not grok_api_key:
        raise RuntimeError("GROK_API_KEY is required for API-only mode ...")
else:
    if grok_fallback:
        raise RuntimeError("GROK_API_FALLBACK_ENABLED is disabled ...")
```

`GROK_API_KEY` không còn bắt buộc khi khởi động live_trading.

**Đơn giản hóa `_resolve_scan_interval()`:**

```python
# Trước
if _use_headless_grok() or _use_headless_gemini():

# Sau
if _use_headless_gemini():
```

---

### 3. `src/live_trading/core/runtime_submodule/main.py`

**Thay imports:**

```python
# Xóa
from src.enrichment.grok_client import GrokClient

# Thêm
from src.enrichment.deepseek_text_client import DeepSeekTextClient
from src.enrichment.fallback_llm_client import FallbackLLMClient
```

**Refactor `_build_default_enrichment_service()`:**

```python
# Trước: yêu cầu GEMINI_TEXT_API_KEY, dùng GrokClient
grok_client = GrokClient(api_key=settings.grok_api_key, ...)
gemini_client = GeminiTextClient(api_key=settings.gemini_text_api_key, ...)

# Sau: yêu cầu DEEPSEEK_API_KEY, DeepSeek primary + Gemini optional fallback
deepseek_client = DeepSeekTextClient(api_key=deepseek_api_key, ...)
gemini_fallback_client = GeminiTextClient(...) if settings.gemini_text_api_key else None
llm_client = FallbackLLMClient(deepseek_client, gemini_fallback_client) if gemini_fallback_client else deepseek_client
```

Kết quả:

- `DataGatherer`: `grok_client=None`, `gemini_client=llm_client` (DeepSeek→Gemini)
- `DualSignalExtractor`: `grok_client=None`, `grok_extract_timeout_sec=None`, extractor dùng `llm_client`
- Required env var đổi từ `GEMINI_TEXT_API_KEY` → `DEEPSEEK_API_KEY`

---

### 4. `src/hermes_orchestrator/orchestrator.py`

**Xóa imports:**

```python
from src.hermes_orchestrator.gemini_reasoner import GeminiReasoner  # removed
```

**Xóa Gemini fallback trong `HermesOrchestrator.__init__()`:**

```python
# Trước
gemini_key = self._resolve_gemini_key()
fallback_reasoner = GeminiReasoner(api_key=gemini_key, target=self._target) if gemini_key else None
self._reasoner = DeepSeekReasoner(..., fallback_reasoner=fallback_reasoner, ...)

# Sau
self._reasoner = DeepSeekReasoner(api_key=deepseek_keys[0], api_keys=deepseek_keys[1:], target=self._target)
```

**Xóa static method `_resolve_gemini_key()`** (không còn cần thiết).

---

## Env vars bị ảnh hưởng

| Env Var | Trước | Sau |
|---|---|---|
| `GROK_API_KEY` | Bắt buộc (live_trading default mode) | Không cần |
| `USE_HEADLESS_GROK` | Dùng để chọn browser/API mode | Ignored |
| `GROK_API_FALLBACK_ENABLED` | Dùng trong validation | Ignored |
| `GROK_EXTRACT_TIMEOUT_SEC` | Dùng cho DualSignalExtractor | Ignored |
| `GEMINI_TEXT_API_KEY` | Bắt buộc (live_trading default) | Optional fallback |
| `DEEPSEEK_API_KEY` | Bắt buộc (hermes + headless) | Bắt buộc toàn bộ |
| `GEMINI_TEXT_API_KEY` (hermes) | Optional fallback | Ignored (fallback removed) |

---

## Lưu ý khi deploy

1. **`GROK_API_KEY` có thể xóa khỏi `.env`** — không còn được đọc trong live_trading hay hermes.
2. **`DEEPSEEK_API_KEY` bắt buộc** cho cả live_trading (default mode) lẫn hermes_orchestrator.
3. **`GEMINI_TEXT_API_KEY` không còn bắt buộc** trong live_trading default mode — nếu có sẽ được dùng làm fallback.
4. Grok vẫn còn trong `src/enrichment/` (grok_client.py, grok_web_client.py, v.v.) nhưng không được gọi từ live_trading. Các module khác (iching, enrichment worker riêng) có thể vẫn dùng Grok nếu cấu hình.
5. `GeminiReasoner` class vẫn còn trong codebase vì `DeepSeekReasoner` kế thừa từ nó — không xóa file.

---

## Files không thay đổi

- `src/enrichment/grok_client.py` — vẫn còn, nhưng không được gọi từ live_trading
- `src/enrichment/grok_web_client.py` — vẫn còn
- `src/hermes_orchestrator/gemini_reasoner.py` — vẫn còn (DeepSeekReasoner extends GeminiReasoner)
- `src/live_trading/headless_mod/config.py` — các helper `_use_headless_grok()`, `_grok_api_fallback_enabled()` vẫn còn trong file nhưng không được gọi từ builders nữa
