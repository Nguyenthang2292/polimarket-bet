# Code Review: Open Position Thesis Revalidation

**Date:** 2026-05-12  
**Files reviewed:**
- `src/live_trading/docs/design/2026-05-10-open-position-thesis-revalidation-no-llm-design.md`
- `src/live_trading/docs/design/2026-05-10-open-position-thesis-revalidation-design.md`
- `src/live_trading/revalidation_service.py`
- `src/pipeline/thesis_evaluator.py`
- `src/execution/close_coordinator.py`
- `src/live_trading/information_ledger.py`
- `src/live_trading/headless_mod/tp.py`
- `tests/pipeline/test_thesis_evaluator.py`
- `tests/live_trading/test_revalidation_cost_control.py`

---

## Đánh giá thiết kế

### No-LLM Design (implement trước)

Thiết kế rất chặt chẽ và có tư duy rõ ràng:

- **Hard rule "no provider calls"** được định nghĩa rõ ràng với danh sách cấm cụ thể
- **Safety-first**: mọi trường hợp thiếu data đều skip, không bao giờ close
- **Deterministic gates** (edge decay, reversal, adverse move, EV decay) là đủ cho bài toán "stored thesis đã stale chưa" mà không cần LLM
- **Shadow mode** cho phép đo false-positive rate miễn phí trước khi bật live
- **Observability**: `llm_calls_total` expected=0 là một regression guardrail rất hay

> Thiết kế no-LLM biến revalidation từ "hỏi lại thị trường" thành "kiểm tra thesis cũ có bị market movement phủ nhận không". Đây là trade-off đúng: giảm chi phí API xuống 0 nhưng vẫn bắt được edge decay/reversal — hai nguyên nhân chính khiến position nên đóng.

### LLM Design (implement sau)

Thiết kế toàn diện hơn, thêm enrichment + Bayesian update + full thesis gates. Phù hợp khi muốn re-research lại market. Phần coordination với TP service qua `PositionCloseCoordinator` Protocol là một quyết định kiến trúc tốt.

---

## Lỗi tìm thấy trong implementation

### BUG 1 — Critical: Adverse Move Gate mâu thuẫn giữa design doc và code

**File:** `src/pipeline/thesis_evaluator.py:225`

```python
@staticmethod
def _adverse_move_against_side(*, side, entry_market_yes, current_market_yes):
    if side == "YES":
        return entry_market_yes - current_market_yes  # ← code hiện tại
    return current_market_yes - entry_market_yes
```

**Design doc nói:**

> YES: `current_market_yes_probability - entry_market_yes_probability >= adverse_move_pp`

Nghĩa là design doc định nghĩa "adverse" cho YES holder là khi market YES probability **tăng**. Nhưng về mặt kinh tế, nếu bạn hold YES và market YES tăng → position profitable hơn, không phải adverse.

**Phân tích:**
- YES holder bị "adverse move" khi market YES probability **giảm** (thị trường đi ngược thesis)
- Code tính `entry - current` → dương khi market giảm = đúng về kinh tế
- Design doc tính `current - entry` → dương khi market tăng = **sai về kinh tế**

**Kết luận:** Design doc viết sai công thức Adverse Move Gate cho YES side. Code implementation vô tình đúng theo logic kinh tế nhưng không align với spec. Cần sửa design doc cho đúng, hoặc xác nhận ý định thực sự là gì.

---

### BUG 2 — Medium: Information EV Decay Gate thiếu skip logic khi entry data missing

**File:** `src/pipeline/thesis_evaluator.py:200`

```python
if current_ev_per_share <= self._min_remaining_ev:
    return CachedThesisRevalidationResult(approved=False, ...)
```

**Design doc nói:**

> This gate must be **skipped, not failed**, if the stored entry snapshot lacks enough values.

`_ev_for_side()` luôn trả về một giá trị tính từ `model_yes` và `market_yes`, nên gate **luôn chạy** kể cả khi `entry_information_ev_per_share` là `None`. Với `min_remaining_ev=0.0` (default), nếu computed EV = 0 thì gate sẽ **fail thay vì skip**.

**Fix cần thiết:** Chỉ chạy EV decay gate khi `entry.entry_information_ev_per_share is not None`.

```python
# Chỉ evaluate gate này khi entry snapshot có đủ EV data
if entry.entry_information_ev_per_share is not None:
    if current_ev_per_share <= self._min_remaining_ev:
        return CachedThesisRevalidationResult(
            approved=False,
            reason=f"information_ev_decay_gate_failed ...",
            failed_gate="information_ev_decay",
            metrics=metrics,
        )
```

---

### BUG 3 — Medium: `is_token_closing` không được check trước khi evaluate

**File:** `src/live_trading/revalidation_service.py`

**Design doc nói (flow):**

> skip if token/market already closing

Nhưng code không gọi `close_coordinator.is_token_closing()` hay `is_market_closing()` trong vòng lặp filter ban đầu (lines 121–171). Nó chỉ gọi `try_acquire()` **sau khi** đã evaluate thesis (line 262).

**Hệ quả:**
- Positions đang được TP service close vẫn bị fetch market data và evaluate thesis — gây tốn tài nguyên không cần thiết
- Không block đúng theo spec

**Fix:** Thêm early check vào vòng lặp filter:

```python
if self._close_coordinator.is_token_closing(token_id) or \
   self._close_coordinator.is_market_closing(market_id):
    self._log_skip(market_id=market_id, token_id=token_id, reason="already_closing")
    continue
```

---

### BUG 4 — Medium: `now_ts` dùng cho idempotency key có thể trùng giữa các cycle

**File:** `src/live_trading/revalidation_service.py:118,271`

```python
now_ts = time.time()  # line 118 — đầu cycle
...
idempotency_key=f"reval-{token_id}-{int(now_ts)}",  # line 271 — sau fetch markets
```

`now_ts` được gán một lần đầu cycle và dùng lại cho mọi close request. Nếu hai cycle liên tiếp xảy ra trong cùng một giây (e.g. scan interval ngắn), idempotency key sẽ trùng nhau cho cùng một `token_id`.

**Fix:** Dùng `uuid4` hoặc dùng `time.time()` tại thời điểm tạo key:

```python
import uuid
idempotency_key=f"reval-{token_id}-{uuid.uuid4().hex[:8]}"
```

---

### BUG 5 — Low: Missing `position_revalidation.snapshot_loaded` log event

**Design doc liệt kê:**

```
position_revalidation.snapshot_loaded
```

Code không emit event này sau khi load entry snapshot thành công. Chỉ là observability gap, không ảnh hưởng logic.

---

## Tóm tắt

| # | Severity | File | Vấn đề |
|---|----------|------|--------|
| 1 | Critical | `thesis_evaluator.py:225` | Adverse Move Gate: design doc viết sai công thức cho YES side — cần reconcile spec với code |
| 2 | Medium | `thesis_evaluator.py:200` | EV Decay Gate không skip khi entry snapshot thiếu EV data (design yêu cầu skip) |
| 3 | Medium | `revalidation_service.py` | Thiếu early check `is_token_closing` trước evaluate, gây evaluate thừa |
| 4 | Medium | `revalidation_service.py:271` | `now_ts` timestamp dùng cho idempotency key có thể trùng giữa các cycle |
| 5 | Low | `revalidation_service.py` | Missing `snapshot_loaded` observability event |

### Ưu tiên fix

1. **Bug 2** (EV Decay Gate) — logic sai, có thể close position khi không nên
2. **Bug 3** (missing early close guard check) — gây evaluate thừa, có thể gây race condition
3. **Bug 1** (Adverse Move Gate direction) — cần thảo luận để xác nhận ý định đúng trước khi fix
4. **Bug 4** (idempotency key) — risk thấp nhưng nên fix để an toàn
5. **Bug 5** (missing log event) — low priority
