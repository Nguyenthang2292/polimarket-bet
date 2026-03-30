# Design: I-Ching Filter — Bộ Lọc Cuối Trước Khi Vào Lệnh

**Date:** 2026-03-30
**Status:** Draft

---

## Understanding Summary

- **What:** Tích hợp module `src/iching` làm bộ lọc cuối cùng trong trading pipeline, sau khi candidate vượt qua tất cả gate (Grok, Scoring, Risk). Đồng thời thêm section tóm tắt kết quả quẻ trên Control Panel GUI.
- **Why:** I-Ching đóng vai trò "market timing filter" — dùng phương pháp Lục Hào Nạp Giáp để đánh giá xem có nên vào lệnh tại thời điểm hiện tại không, bổ sung cho các yếu tố định lượng đã có.
- **Who:** Developer/trader vận hành Polymarket bot dashboard.
- **Key constraints:**
  - Gieo ngẫu nhiên (`prepare_hexagram()`) cho mỗi trade candidate
  - Dùng RAGChain pipeline mode "Đánh bạc (Casino)" — 5 steps + synthesis + verdict
  - Chỉ gieo cho candidate đã qua tất cả gates; iterate qua từng candidate theo thứ tự đã sort (liquidity/volume DESC)
  - Nếu verdict NO → skip candidate đó, thử candidate tiếp theo (gieo quẻ mới)
  - `iching_filter_enabled: bool` trong settings + toggle trên GUI
  - Toggle `iching_filter_enabled` chỉ đổi **in-memory** (không ghi file), restart app sẽ reset về giá trị trong `.env`
  - GUI: tóm tắt ngắn gọn (verdict badge, market_id, nhật thần, nguyệt lệnh, Thế/Ứng, hào động)
- **Non-goals:** Không thay đổi backend AWS, không tạo knowledge files mới, không hiển thị step-by-step reasoning trên GUI, không ảnh hưởng đến risk gate hoặc sizing logic.

---

## Assumptions

1. `BETTING_KNOWLEDGE_DIR = KNOWLEDGE_DIR / "predict" / "betting"` đã tồn tại với 5 files Casino: `00-tong-quan`, `01-tai-o-the-cung`, `02-tai-o-ung-cung`, `03-tai-dong-sinh-nguoi-khac`, `04-quan-huynh-cung-dong`.
2. LLM client là Gemini, lấy key từ `settings.gemini_text_api_key` (đã có trong `src/config.py`).
3. Latency ~15–35 giây mỗi candidate là chấp nhận được.
4. Khi `iching_filter_enabled = false`, pipeline hoạt động nguyên trạng — không gọi bất kỳ code iching nào.
5. Filter chỉ áp dụng cho **paper trading runtime** (`src/paper_trading/runtime.py`). Live trading (nếu có sau này) sẽ tái sử dụng cùng class.
6. Verdict được trích xuất bằng cùng logic của `test_an_que.py`: `"YES" if "YES" in raw.upper() else "NO"`.

---

## Decision Log

| Decision | Alternatives Considered | Reason |
|----------|------------------------|--------|
| Filter nằm trong `runtime.py` sau `decision.action == "ENTER"`, không nằm trong `DecisionEngine` | Chèn vào `DecisionEngine.decide()` | `DecisionEngine` là sync; RAGChain là async. Tránh thay đổi signature của `DecisionEngine`. |
| Class riêng `IChingFilter` trong `src/iching/filter.py` | Inline code trong runtime | Tách biệt rõ ràng, testable, tái sử dụng cho live trading sau này. |
| Tạo subclass `_NonStreamingRAGChain` thay vì gọi trực tiếp `_build_prompt`/`_synthesize` từ `IChingFilter` | Gọi private methods trực tiếp từ filter | Giữ encapsulation sạch: private methods chỉ được dùng trong class/subclass của chain. |
| Khi RAG/LLM lỗi thì filter fail-closed (`return False`) | Fail-open (`return True`) | Ưu tiên an toàn vốn: không đủ tín hiệu thì không vào lệnh. |
| Toggle `iching_filter_enabled` chỉ in-memory | Persist vào `control_config.yaml` | Yêu cầu vận hành: restart quay về giá trị chuẩn trong `.env`. |
| Publish event `ICHING_RESULT` lên bus | GUI tự call IChingFilter | Nhất quán với pattern event-driven hiện có (DATA_UPDATED, AWS_STATUS...). |
| Verdict là YES/NO đơn giản | Score/threshold | Giữ đơn giản, nhất quán với pipeline `test_an_que.py` đã validated. |
| GUI section đặt ở cuối Control Panel sau AWS section | Tab riêng, panel riêng | Không thêm tab mới, giữ gọn gàng theo tinh thần consolidate-tabs. |

---

## Detailed Design

### 1. `src/config.py` — Thêm setting

```python
# I-Ching filter
iching_filter_enabled: bool = False
```

Đặt sau `paper_data_ttl_days`, trước phần DynamoDB.

---

### 2. `src/iching/filter.py` — New file

```python
"""
IChingFilter: Bộ lọc cuối cùng trước khi vào lệnh, dựa trên quẻ Lục Hào Nạp Giáp.
"""
from __future__ import annotations

import asyncio
from typing import Any

from src.iching._config import KNOWLEDGE_DIR
from src.iching.core.data_models import IChingResult
from src.iching.core.hexagram import prepare_hexagram
from src.iching.core.local_builder import an_que
from src.iching.rag.chain import RAGChain, ChainResult

_BETTING_KNOWLEDGE_DIR = KNOWLEDGE_DIR / "predict" / "betting"

# Steps cho mode "Đánh bạc (Casino)"
_CASINO_STEP_IDS: set[str] = {
    "tong-quan",
    "tai-o-the-cung",
    "tai-o-ung-cung",
    "tai-dong-sinh-nguoi-khac",
    "quan-huynh-cung-dong",
}


class IChingFilter:
    """
    Gieo quẻ ngẫu nhiên cho một trade candidate và trả về verdict YES/NO.

    Sử dụng:
        filter = IChingFilter(llm_client=..., bus=...)
        approved = await filter.check_candidate(market_id="MKT-001")
    """

    def __init__(self, llm_client: Any, bus: Any) -> None:
        self._llm_client = llm_client
        self._bus = bus

    async def check_candidate(self, market_id: str) -> bool:
        """
        Gieo quẻ, chạy RAG pipeline, trích xuất verdict YES/NO.
        Publish ICHING_RESULT lên bus.
        Trả về True nếu YES (cho phép vào lệnh), False nếu NO (skip).
        """
        # 1. Gieo quẻ ngẫu nhiên
        line_info = prepare_hexagram()
        lines = [1 if h["is_solid"] else 0 for h in line_info]
        moving = [bool(h["is_red"]) for h in line_info]

        # 2. An quẻ (offline, dùng datetime hiện tại)
        result: IChingResult = an_que(lines, moving)

        # 3. Chạy RAGChain — betting/casino mode (qua subclass non-streaming)
        chain = _NonStreamingRAGChain(
            knowledge_dir=_BETTING_KNOWLEDGE_DIR,
            llm_client=self._llm_client,
            base_knowledge_dir=KNOWLEDGE_DIR,
            allowed_step_ids=_CASINO_STEP_IDS,
        )
        chain_result = await chain.run(result)
        final = chain_result.final_interpretation

        # 4. Trích xuất verdict YES/NO
        verdict_prompt = (
            "Dựa trên phân tích quẻ I Ching (loại cược: Đánh bạc) dưới đây, "
            "hãy đưa ra kết luận CUỐI CÙNG cho quyết định đặt cược:\n\n"
            f"{final}\n\n"
            "Chỉ trả lời đúng 1 từ: YES hoặc NO."
        )
        raw = await chain.gemini.complete(verdict_prompt)
        verdict = "YES" if "YES" in raw.upper() else "NO"

        # 5. Publish ICHING_RESULT event lên bus
        dong_haos = [str(h.hao) for h in result.que_phai if h.is_dong]
        self._bus.publish(
            "ICHING_RESULT",
            {
                "market_id": market_id,
                "verdict": verdict,
                "nhat_than": result.nhat_than,
                "nguyet_lenh": result.nguyet_lenh,
                "the_vi_tri": result.the_vi_tri,
                "ung_vi_tri": result.ung_vi_tri,
                "dong_haos": dong_haos,
                "final_interpretation": final,
            },
        )

        return verdict == "YES"


class _NonStreamingRAGChain(RAGChain):
    """Pattern giống _StreamingRAGChain nhưng không callback, chỉ filter step IDs."""

    def __init__(self, *, allowed_step_ids: set[str], **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self._allowed_step_ids = allowed_step_ids

    async def run(self, iching_result: IChingResult) -> ChainResult:
        working_hexagram = self._ensure_structured_signals(iching_result)
        all_steps = self.loader.load_steps()
        steps_meta = [s for s in all_steps if s.step_id in self._allowed_step_ids]

        results: list[StepResult] = []
        accumulated_context = ""
        for step in steps_meta:
            docs = self.loader.load_topic(step.file)
            prompt = self._build_prompt(working_hexagram, docs, step, accumulated_context)
            response = await self.gemini.complete(prompt)
            step_result = StepResult(step.step_id, step.topic, response)
            results.append(step_result)
            accumulated_context += f"\n### {step.topic}\n{response}\n"

        final = await self._synthesize(working_hexagram, accumulated_context)
        return ChainResult(
            steps=results,
            final_interpretation=final,
            hexagram_context=working_hexagram.to_dict(),
        )
```

---

### 3. `src/paper_trading/runtime.py` — Tích hợp filter vào loop

#### 3a. Import + khởi tạo filter

Trong `PaperTradingRuntime.__init__()`, thêm:

```python
# I-Ching filter (lazy, chỉ khởi tạo khi iching_filter_enabled=True)
self._iching_filter: object | None = None
```

Trong method `_build_iching_filter()` (thêm mới):

```python
def _build_iching_filter(self) -> object | None:
    from src.config import settings
    if not _setting_value(settings.iching_filter_enabled):
        return None
    from src.enrichment.gemini_text_client import GeminiTextClient
    from src.iching.filter import IChingFilter
    llm_client = GeminiTextClient(
        api_key=_setting_value(settings.gemini_text_api_key),
        model=_setting_value(settings.gemini_text_model),
    )
    return IChingFilter(llm_client=llm_client, bus=self._bus)
```

#### 3b. Chèn filter sau `decision.action == "ENTER"` check

```python
# Hiện tại (line 421):
if decision.action != "ENTER":
    continue

# THÊM VÀO SAU ĐÓ:
if settings.iching_filter_enabled:
    if self._iching_filter is None:
        self._iching_filter = self._build_iching_filter()
    iching_approved = await self._iching_filter.check_candidate(candidate.market_id)
    if not iching_approved:
        publish_paper_log_line(
            self._bus,
            source="paper-runtime",
            level="info",
            message=f"I-Ching filter: skip {candidate.market_id} (verdict NO)",
            market_id=candidate.market_id,
        )
        continue  # Thử candidate tiếp theo

# Tiếp tục: quote + execute...
```

---

### 4. `src/gui/panels/control.py` — Thêm I-Ching section

#### 4a. Thêm `_build_iching_section()` method

Đặt sau `_build_aws_section()`:

```python
def _build_iching_section(self) -> None:
    dpg.add_separator()
    dpg.add_spacer(height=8)
    dpg.add_text("I-CHING FILTER", color=(181, 228, 140))
    dpg.add_separator()
    dpg.add_spacer(height=6)
    dpg.add_text("-", tag="iching_verdict_text")
    dpg.add_spacer(height=4)
    dpg.add_text("-", tag="iching_market_id")
    dpg.add_text("-", tag="iching_nhat_nguyet")
    dpg.add_text("-", tag="iching_the_ung")
    dpg.add_text("-", tag="iching_dong_haos")
```

#### 4b. Gọi trong `build()`

Sau `self._build_aws_section()`:

```python
dpg.add_spacer(height=12)
self._build_iching_section()
```

#### 4c. Subscribe `ICHING_RESULT` trong `_bind_subscriptions()`

```python
self._bus.subscribe("ICHING_RESULT", self._on_iching_result)
```

#### 4d. Handler `_on_iching_result()`

```python
def _on_iching_result(self, payload: dict | None) -> None:
    data = self._payload_dict(payload)
    if not data:
        return

    verdict = data.get("verdict", "?")
    market_id = data.get("market_id", "-")
    nhat_than = data.get("nhat_than", "-")
    nguyet_lenh = data.get("nguyet_lenh", "-")
    the_vi_tri = data.get("the_vi_tri")
    ung_vi_tri = data.get("ung_vi_tri")
    dong_haos = data.get("dong_haos", [])

    if verdict == "YES":
        verdict_text = "YES — NÊN VÀO LỆNH"
        verdict_color = (123, 237, 159)
    elif verdict == "NO":
        verdict_text = "NO — KHÔNG VÀO LỆNH"
        verdict_color = (247, 37, 133)
    else:
        verdict_text = "?"
        verdict_color = (255, 214, 10)

    self._set_text_value("iching_verdict_text", verdict_text)
    self._set_text_color("iching_verdict_text", verdict_color)
    self._set_text_value("iching_market_id", f"Market: {market_id}")
    self._set_text_value("iching_nhat_nguyet", f"Nhật Thần: {nhat_than}   Nguyệt Lệnh: {nguyet_lenh}")
    the_text = f"Hào {the_vi_tri}" if the_vi_tri else "-"
    ung_text = f"Hào {ung_vi_tri}" if ung_vi_tri else "-"
    self._set_text_value("iching_the_ung", f"Thế: {the_text}   Ứng: {ung_text}")
    dong_text = ", ".join(dong_haos) if dong_haos else "không có"
    self._set_text_value("iching_dong_haos", f"Hào động: {dong_text}")
```

---

### 5. GUI Toggle — Control Panel

Thêm toggle button `iching_filter_enabled` vào phần Settings controls của Control Panel (cạnh toggle `martingale_enabled` hiện có), dùng cùng pattern `_refresh_summary()`.

**Behavior:** chỉ update `settings.iching_filter_enabled` trong memory, **không** lưu `control_config.yaml`.

---

## Data Flow

```
PaperTradingRuntime.run_cycle()
  │
  ├── for candidate in candidates (sorted by liquidity/volume DESC):
  │     │
  │     ├── enrichment_service.process(candidate)
  │     ├── DecisionEngine.decide(candidate, signal, ...) → ENTER / SKIP
  │     │     ├── Grok gate
  │     │     ├── Scoring gate (edge_score ≥ 0.05, agreement ≥ 0.60)
  │     │     └── Risk gate
  │     │
  │     ├── [NEW] if iching_filter_enabled:
  │     │         IChingFilter.check_candidate(market_id)
  │     │           ├── prepare_hexagram() → random lines
  │     │           ├── an_que(lines, moving) → IChingResult
  │     │           ├── RAGChain (casino mode, 5 steps) → ChainResult
  │     │           ├── LLM verdict → "YES" / "NO"
  │     │           ├── bus.publish("ICHING_RESULT", {...})
  │     │           └── return bool
  │     │
  │     └── if approved: execute trade → break
  │
  └── GUI subscribes ICHING_RESULT → update I-Ching section
```

---

## New Event: `ICHING_RESULT`

```python
{
    "market_id": str,          # Market đang xét
    "verdict": "YES" | "NO",   # Kết quả quẻ
    "nhat_than": str,          # Ví dụ: "Giáp Tý"
    "nguyet_lenh": str,        # Ví dụ: "Mão"
    "the_vi_tri": int | None,  # Vị trí hào Thế (1-6)
    "ung_vi_tri": int | None,  # Vị trí hào Ứng (1-6)
    "dong_haos": list[str],    # Danh sách hào động, ví dụ ["2", "5"]
    "final_interpretation": str, # Tổng hợp từ LLM (không hiển thị GUI nhưng lưu trong event)
}
```

---

## Implementation Order

- [x] Thêm `iching_filter_enabled: bool = False` vào `src/config.py`
- [x] Tạo `src/iching/filter.py` với class `IChingFilter`
- [x] Thêm `_build_iching_filter()` vào `PaperTradingRuntime`
- [x] Chèn filter call vào `run_cycle()` sau `decision.action != "ENTER"` check
- [x] Thêm `_build_iching_section()` vào `ControlPanel`
- [x] Thêm `_on_iching_result()` handler + subscribe `ICHING_RESULT`
- [x] Gọi `_build_iching_section()` từ `build()`
- [x] Thêm GUI toggle cho `iching_filter_enabled`
- [x] Viết unit tests cho `IChingFilter` (mock RAGChain)

---

## Risk Notes

- **`prepare_hexagram()` side effect:** Hàm này ghi file `hexagram.png` vào `src/iching/images/`. Trong môi trường concurrent không gây race condition vì filter chỉ chạy 1 candidate tại một thời điểm.
- **LLM API failure:** `check_candidate()` phải `try/except` theo hướng **fail-closed**: lỗi timeout/API/RAG => trả `False` và skip candidate.
- **`chain._build_prompt` và `chain._synthesize` là private methods**: dùng subclass `_NonStreamingRAGChain` (pattern tương tự `_StreamingRAGChain`), không gọi private trực tiếp từ `IChingFilter`.
- **`iching_filter_enabled` trên GUI:** chỉ in-memory, không persist. Restart app đọc lại từ `.env`.
