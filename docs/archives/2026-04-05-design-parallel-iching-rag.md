# Design: Parallel I-Ching RAG Chain

**Ngày:** 2026-04-05
**Status:** Approved — ready for implementation
**File target:** `src/iching/rag/chain.py` → `_NonStreamingRAGChain.run()`

---

## 1. Bối Cảnh & Vấn Đề

### Hiện trạng

Bước luận i-ching trong live trade (auto và manual) đang chậm vì `_NonStreamingRAGChain.run()` gọi Gemini API **tuần tự** cho từng bước phân tích:

```
Step 1 → await → Step 2 → await → Step 3 → await → Step 4 → await → Step 5 → await → Synthesis → await → Verdict
         T1              T2              T3              T4              T5              T6              T7
```

Tổng: **7 lần chờ API** liên tiếp, mỗi lần ~1-3 giây → tổng ~7-21 giây/lần luận.

### Root Cause

Trong `_NonStreamingRAGChain.run()` (`src/iching/rag/chain.py:41`):

```python
accumulated_context = ""
for idx, step in enumerate(steps_meta, start=1):
    docs = self.loader.load_topic(step.file)
    prompt = self._build_prompt(working_hexagram, docs, step, accumulated_context)
    response = await self.gemini.complete(prompt)  # ← BLOCKING
    accumulated_context += f"\n### {step.topic}\n{response}\n"
```

Mỗi step nhận `accumulated_context` (output của tất cả step trước) → tạo ra **rolling dependency chain**.

### Phân Tích Dependency

5 bước được dùng trong `IChingFilter` (`_CASINO_STEP_IDS`):

| Thứ tự | step_id | Topic | Dependency thật sự |
|--------|---------|-------|---------------------|
| 1 | `tong-quan` | Tổng Quan | Không — chỉ cần data quẻ gốc |
| 2 | `tai-o-the-cung` | Tài ở Thế Cung | **Soft** — cần context tổng quan |
| 3 | `tai-o-ung-cung` | Tài ở Ứng Cung | **Soft** — cần context tổng quan |
| 4 | `tai-dong-sinh-nguoi-khac` | Tài Động Sinh Người Khác | **Soft** — cần context tổng quan |
| 5 | `quan-huynh-cung-dong` | Quan Huynh Cùng Động | **Soft** — cần context tổng quan |

**Kết luận:** Bước 2-5 phân tích các khía cạnh **độc lập** của quẻ. Chúng không cần output của nhau — chỉ cần "nhất quán" với bước tổng quan. Bước synthesis cuối sẽ tổng hợp tất cả.

---

## 2. Giải Pháp: Approach B — Step 1 Sequential, Steps 2-5 Parallel

### Flow mới

```
Step 1 (tong-quan) → await
                        ↓ shared_context
         ┌──────────────┬──────────────┬──────────────┐
      Step 2          Step 3         Step 4          Step 5
      await           await          await           await
         └──────────────┴──────────────┴──────────────┘
                        ↓ asyncio.gather() — 1 lần chờ
                   Synthesis → await
                        ↓
                    Verdict → await
```

Tổng: **4 lần chờ** (1 + 1-parallel + 1 + 1) thay vì 7.

### Performance Gain

| | Hiện tại | Sau upgrade |
|--|---------|-------------|
| Số lần chờ API | 7 | 4 |
| Thời gian ước tính (1.5s/call) | ~10.5s | ~6s |
| Thời gian ước tính (3s/call) | ~21s | ~12s |
| Speedup | 1× | ~1.75× |

---

## 3. Thiết Kế Chi Tiết

### 3.1 File thay đổi

Chỉ cần thay đổi **1 method** trong **1 file**:

- **File:** `src/iching/rag/chain.py`
- **Class:** `_NonStreamingRAGChain` (subclass, không ảnh hưởng `RAGChain` base)
- **Method:** `run(self, iching_result: IChingResult) -> ChainResult`

### 3.2 Import cần thêm

```python
import asyncio  # thêm vào đầu file
```

### 3.3 Pseudocode mới cho `_NonStreamingRAGChain.run()`

```python
async def run(self, iching_result: IChingResult) -> ChainResult:
    working_hexagram = self._ensure_structured_signals(iching_result)
    all_steps = self.loader.load_steps()
    steps_meta = [step for step in all_steps if step.step_id in self._allowed_step_ids]
    total = len(steps_meta)

    # --- Bước 1: chạy tuần tự (tong-quan) ---
    first_step = steps_meta[0]
    docs = self.loader.load_topic(first_step.file)
    prompt = self._build_prompt(working_hexagram, docs, first_step, "")
    first_response = await self.gemini.complete(prompt)
    first_result = StepResult(first_step.step_id, first_step.topic, first_response)

    shared_context = f"\n### {first_step.topic}\n{first_response}\n"

    # --- Bước 2-N: chạy song song, cùng dùng output bước 1 làm context ---
    parallel_steps = steps_meta[1:]

    async def _run_step(step: ReasoningStep) -> StepResult:
        docs = self.loader.load_topic(step.file)
        prompt = self._build_prompt(working_hexagram, docs, step, shared_context)
        response = await self.gemini.complete(prompt)
        return StepResult(step.step_id, step.topic, response)

    parallel_results: list[StepResult] = await asyncio.gather(
        *[_run_step(step) for step in parallel_steps]
    )

    # --- Kết hợp theo thứ tự gốc ---
    results = [first_result, *parallel_results]
    accumulated_context = "".join(
        f"\n### {r.topic}\n{r.reasoning}\n" for r in results
    )

    # --- Synthesis + Verdict (giữ nguyên như cũ) ---
    final = await self._synthesize(working_hexagram, accumulated_context)

    return ChainResult(
        steps=results,
        final_interpretation=final,
        hexagram_context=working_hexagram.to_dict(),
    )
```

### 3.4 Không thay đổi

| Component | Trạng thái |
|-----------|------------|
| `RAGChain.run()` (base class) | Không đổi |
| `IChingFilter.check_candidate()` | Không đổi |
| `_build_prompt()` | Không đổi |
| `_synthesize()` | Không đổi |
| Verdict logic (`YES`/`NO`) | Không đổi |
| Event bus publish | Không đổi |
| Manual signal runner | Không đổi |
| Live trading runtime | Không đổi |

---

## 4. Edge Cases & Error Handling

### 4.1 Nếu chỉ có 1 step (steps_meta có 1 phần tử)

`parallel_steps = []` → `asyncio.gather()` trả về list rỗng ngay lập tức → không lỗi, chạy như cũ.

### 4.2 Nếu 1 trong các bước song song lỗi

`asyncio.gather()` mặc định sẽ **raise exception đầu tiên** gặp phải. IChingFilter đã có `try/except` bao ngoài (`filter.py:78-147`) → fail-closed, publish `verdict=NO`. Hành vi giống như hiện tại.

### 4.3 Rate limit 429 từ Gemini

Với key rotation, 4 concurrent calls sẽ dùng 4 key khác nhau → không bị rate limit trên cùng 1 key. Monitor log nếu thấy lỗi 429.

### 4.4 Thứ tự kết quả

`asyncio.gather()` **đảm bảo trả về kết quả theo thứ tự** input, không phải thứ tự hoàn thành. `results` sẽ luôn là `[tong-quan, tai-o-the-cung, tai-o-ung-cung, tai-dong-sinh-nguoi-khac, quan-huynh-cung-dong]`.

---

## 5. Testing Strategy

### 5.1 Unit test: kiểm tra parallel execution

```python
# Mock gemini client để đo thứ tự và concurrency
call_order = []
async def mock_complete(prompt):
    call_order.append(...)
    await asyncio.sleep(0.1)
    return "response"
```

Kiểm tra:
- `call_order[0]` là tong-quan
- Calls 1-4 được gọi **trước khi** bất kỳ call nào return (concurrency thật)
- `ChainResult.steps` có đúng thứ tự

### 5.2 Integration test

Chạy thủ công 1 lần với live Gemini key, so sánh:
- Thời gian trước/sau
- Chất lượng `final_interpretation` có tương đương không

---

## 6. Decision Log

| Quyết định | Alternatives | Lý do chọn |
|------------|-------------|------------|
| Chỉ step 1 sequential, 2-5 parallel | A: tất cả parallel; C: giữ nguyên | Giữ context tổng quan cho các bước sau, cân bằng chất lượng và tốc độ |
| Dùng `asyncio.gather()` | `asyncio.create_task()` manual | `gather()` ngắn gọn hơn, đảm bảo thứ tự output, xử lý exception nhất quán |
| Chỉ sửa `_NonStreamingRAGChain.run()` | Sửa base `RAGChain.run()` | Không ảnh hưởng base class, isolate thay đổi |
| Shared context = chỉ output step 1 | Shared context = rỗng | Duy trì "nền tổng quan" cho nhất quán, gần với behavior cũ nhất |
| `asyncio.gather()` raise on first error | `return_exceptions=True` | Giữ nguyên fail-fast behavior, IChingFilter đã handle exception |
| Key rotation giải quyết rate limit | Throttle/semaphore | User xác nhận đã dùng key rotation |

---

## 7. Checklist Trước Khi Implement

- [ ] Xác nhận `import asyncio` chưa có trong `chain.py`
- [ ] Confirm `steps_meta[0]` luôn là `tong-quan` (đã verify: YAML listing đảm bảo)
- [ ] Chạy existing tests sau khi sửa
- [ ] So sánh thời gian thực tế trước/sau bằng log timestamps
