# Design: Migrate GeminiTextClient sang Native Async API

**Ngày tạo:** 2026-04-06
**Trạng thái:** Đã implement phần code và test. Smoke test thật còn bị chặn bởi API key môi trường không hợp lệ.
**Liên quan:** `docs/design-time-check-button.md` - lỗi `TimeoutError` đã được giảm symptom trước đó, tài liệu này là fix tầng gốc.

---

## Vấn đề cần giải quyết

### Zombie Thread Problem

Khi `asyncio.wait_for(timeout=60.0)` fire:

```text
asyncio.wait_for()
  -> cancels Task
       -> propagates CancelledError vào asyncio.to_thread()
            -> coroutine bị cancel ✓
            -> NHƯNG: blocking thread vẫn tiếp tục chạy trong ThreadPool ✗
                       (OS-level HTTP request không bị interrupt)
```

Thread đó chiếm slot ThreadPool cho đến khi HTTP request tự hoàn thành hoặc OS timeout.
Nếu timeout xảy ra liên tục thì zombie thread tích lũy, `asyncio.to_thread()` mới phải chờ slot trống,
và toàn bộ event loop có thể bị stall.

### Scope thực tế

Tất cả caller của `complete_with_search()` và `complete()` đều dùng chung `GeminiTextClient`
(hoặc `RotatingGeminiClient` bọc lại). Trước khi sửa không có HTTP-level timeout nào được cấu hình.

| Caller | Có `asyncio.wait_for`? | Timeout |
|--------|------------------------|---------|
| `time_checker.py` | Có | 60s |
| `sources.py` | Có | 30s |
| `data_gatherer.py` | Không | Không giới hạn |
| `live_state.py` | Không | Không giới hạn |
| `signal_extractor.py` | Không | Không giới hạn |

---

## Root Fix: Dùng Native Async API của google-genai SDK

SDK `google-genai` 1.67.0 hỗ trợ async API qua `client.aio.*`:

- `await client.aio.models.generate_content(...)`
- `response = await client.aio.models.list(...)`
- `async for model in response`

Khi dùng native async, `asyncio.wait_for` cancel đúng ở tầng `httpx` async, không để lại zombie thread.

### Thay đổi kiến trúc

```text
TRƯỚC:
asyncio.wait_for()
  -> asyncio.to_thread(client.models.generate_content)
       -> Thread pool [blocking HTTP]

SAU:
asyncio.wait_for()
  -> await client.aio.models.generate_content()
       -> httpx async HTTP
```

---

## Defense-in-Depth: HTTP-level Timeout

Thêm timeout ở tầng HTTP client (`genai.Client`) làm lớp bảo vệ thứ hai.
Giá trị chọn là `70_000` ms, cao hơn `asyncio.wait_for` lớn nhất (`60s`) một khoảng buffer.

```text
asyncio.wait_for(60s) -> fire trước -> cancel request
HTTP timeout (70s)    -> fire nếu caller nào đó không bọc wait_for
```

---

## To-Do Tasks

### TASK 1 - Cấu hình HTTP timeout trong `_build_client()`

**File:** `src/enrichment/gemini_text_client.py`

- [x] 1.1 Thêm import `from google.genai import types` bên trong `_build_client()`
- [x] 1.2 Khởi tạo client với HTTP timeout:
  ```python
  return genai.Client(
      api_key=api_key,
      http_options=types.HttpOptions(timeout=70_000),
  )
  ```
- [x] 1.3 Chạy existing tests để confirm không break

### TASK 2 - Migrate `_generate_content()` sang `client.aio`

**File:** `src/enrichment/gemini_text_client.py`

- [x] 2.1 Thay call site đầu tiên sang `await self._client.aio.models.generate_content(**kwargs)`
- [x] 2.2 Thay call site fallback retry sau 404 sang `await self._client.aio.models.generate_content(**kwargs)`
- [x] 2.3 Verify cả hai call site đã được thay, không còn `asyncio.to_thread` ở `_generate_content()`

### TASK 3 - Migrate model discovery sang async

**File:** `src/enrichment/gemini_text_client.py`

- [x] 3.1 Đổi `_discover_latest_model` sang async
  Ghi chú thực tế với SDK 1.67.0: `client.aio.models.list()` là coroutine trả về `AsyncPager`,
  nên code đúng là:
  ```python
  pager = await self._client.aio.models.list()
  async for item in pager:
      ...
  ```
- [x] 3.2 Cập nhật `_resolve_model_name()` bỏ `asyncio.to_thread`

### TASK 4 - Dọn dẹp imports

**File:** `src/enrichment/gemini_text_client.py`

- [x] 4.1 Giữ `import asyncio` vì `asyncio.Lock()` vẫn dùng trong `__init__`
- [x] 4.2 Verify không còn `asyncio.to_thread` nào trong file

### TASK 5 - Cập nhật test mocks sang async

**File:** `tests/enrichment/test_gemini_text_client.py`

- [x] 5.1 Tạo `_AsyncModelIterator`
- [x] 5.2 Tạo `_FakeAioModels`
- [x] 5.3 Tạo `_FakeAioClient` và cập nhật `_FakeClient`
- [x] 5.4 Cập nhật test retry 404 với `_FakeAioModels404`
- [x] 5.5 Chạy toàn bộ test suite enrichment và xác nhận green

### TASK 6 - Thêm test mới: verify cancellation

**File:** `tests/enrichment/test_gemini_text_client.py`

- [x] 6.1 Thêm test `test_complete_can_be_cancelled_by_wait_for`

### TASK 7 - Smoke test tích hợp (manual)

- [ ] 7.1 Chạy Gemini Search call thực tế trên môi trường thật
  Kết quả 2026-04-06: code đã qua được phần async discovery mới, nhưng request thật bị chặn bởi
  `ClientError: 400 INVALID_ARGUMENT` do API key hiện tại không hợp lệ.
- [x] 7.2 Force timeout bằng `asyncio.wait_for(timeout=0.01)` trong script smoke và xác nhận coroutine bị hủy nhanh
- [x] 7.3 Không cần khôi phục timeout trong mã nguồn vì timeout `0.01` chỉ dùng trong script smoke tạm thời, không sửa code/app config

---

## Thứ tự implement

```text
TASK 1 -> TASK 2 -> TASK 3 -> TASK 4 -> TASK 5 -> TASK 6 -> TASK 7
```

Mỗi task đều đã được chạy test trước khi chuyển bước tiếp theo.

---

## Files thay đổi

| File | Loại thay đổi |
|------|---------------|
| `src/enrichment/gemini_text_client.py` | Sửa `_build_client`, `_generate_content`, `_discover_latest_model`, `_resolve_model_name` |
| `tests/enrichment/test_gemini_text_client.py` | Sửa toàn bộ mock classes và thêm cancellation test |

**Không thay đổi:**

- `src/enrichment/rotating_gemini_client.py`
- `src/enrichment/enrichment_service.py`
- Các caller hiện có (`time_checker.py`, `sources.py`, `live_state.py`, ...)

---

## Kết quả xác minh

- [x] `.\.venv\Scripts\python -m pytest tests/enrichment/test_gemini_text_client.py -v`
- [x] `.\.venv\Scripts\python -m pytest tests/enrichment/ -v`
- [x] `Select-String -Path src\enrichment\gemini_text_client.py -Pattern 'to_thread'`
  Kết quả rỗng

Smoke test thực tế ngày 2026-04-06:

- `GeminiTextClient.complete_with_search(...)` không còn lỗi contract cũ kiểu
  `async for requires an object with __aiter__ method, got coroutine`
- Live API call bị chặn bởi credential môi trường:
  `400 INVALID_ARGUMENT ... API key not valid`
- Forced timeout trực tiếp trên client trả về `forced_timeout=True`

---

## Lưu ý rủi ro còn lại

| Rủi ro | Mức độ | Biện pháp |
|--------|--------|-----------|
| Caller không bọc `asyncio.wait_for` vẫn có thể chờ rất lâu nếu API/network treo | Cao | Tách issue riêng nếu cần, vì scope hiện tại chỉ fix native async + HTTP timeout |
| Smoke test thật chưa xác nhận được đường đi end-to-end do API key invalid | Trung bình | Cần chạy lại khi môi trường có API key hợp lệ |
