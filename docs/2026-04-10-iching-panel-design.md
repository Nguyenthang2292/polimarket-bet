# I Ching Panel — Design Spec

**Date:** 2026-04-10  
**Status:** Approved

---

## 1. Tổng quan

Tích hợp tính năng bói quẻ I Ching vào GUI chính dưới dạng tab mới **IQUE**, thay thế script độc lập `scripts/test_an_que.py`. Panel cho phép người dùng:

1. Paste link trận đấu Polymarket → lấy tên 2 đội → chọn đội cần phân tích
2. Bấm **An Quẻ** → hệ thống tự random sinh quẻ, render ảnh quẻ và bảng quẻ đầy đủ
3. Chạy song song 2 RAG pipeline (Gemini + Grok) có nhúng ngữ cảnh trận đấu vào tất cả các bước
4. Hiển thị 2 cột kết quả độc lập: `final_interpretation` và verdict `YES/NO` của mỗi model

---

## 2. Vị trí tab trong sidebar

- **Label:** `IQUE`
- **Vị trí:** Ngay trước `SIG` trong danh sách `PANELS` của `src/gui/app.py`
- Danh sách mới: `["control", "tp", "iching", "manual_signal", "hedge", "pipeline", "paper"]`

---

## 3. Các file thay đổi

| File | Loại | Mô tả |
|---|---|---|
| `src/gui/panels/iching.py` | Mới | `IChingPanel(BasePanel)` — toàn bộ UI và orchestration |
| `src/enrichment/grok_llm_adapter.py` | Mới | `GrokLLMAdapter` implement Protocol `LLMClient` |
| `src/gui/app.py` | Sửa | Thêm `"iching"` vào `PANELS` và `PANEL_LABELS` |
| `src/gui/__main__.py` | Sửa | Khởi tạo và đăng ký `IChingPanel` vào `PANEL_REGISTRY` |

`scripts/test_an_que.py` **giữ nguyên** — không xóa, dùng để tham chiếu / chạy độc lập khi cần.

---

## 4. UI Layout

```
┌─────────────────────────────────────────────────────────────────────┐
│  I Ching - Bói Quẻ Trận Đấu                                        │
├─────────────────────────────────────────────────────────────────────┤
│  TRẬN ĐẤU                                                           │
│  [_____ paste link polymarket _____________________] [Lấy trận]    │
│  Status: "Chưa có trận"                                             │
│  ☐ Manchester City   ☐ Real Madrid                                  │
│                                                                     │
│  [An Quẻ]                                                           │
├─────────────────────────────────────────────────────────────────────┤
│  QUẺ PHẢI              │  QUẺ TRÁI                                  │
│  [image 200x200]       │  [image 200x200]                           │
│  Nhật thần: ...   Nguyệt lệnh: ...   Ngăn: ...                     │
│  [bảng Quẻ Phải: Hào/T.Ứ/Lục Thần/Can Chi/P.Thần/T.K]             │
│  [bảng Quẻ Trái: Lục Thần/Can Chi/Lục Thú/T.K/Hào]                 │
│  [bảng V-S Quẻ Phải: Can Chi/V-S/T.S-Ngày/T.S-Tháng]              │
│  [bảng V-S Quẻ Trái: Can Chi/V-S/T.S-Ngày/T.S-Tháng]              │
├─────────────────────────────────────────────────────────────────────┤
│  PHÂN TÍCH  [context: "Man City vs Real Madrid — đội: Man City"]   │
│                                                                     │
│  ── GEMINI ─────────────────┬── GROK ────────────────────────────  │
│  [scrollable text]          │  [scrollable text]                    │
│  Status: Đang chạy bước...  │  Status: Đang chạy bước...           │
│  ■ NÊN ĐẶT CƯỢC            │  ■ KHÔNG NÊN ĐẶT CƯỢC               │
└─────────────────────────────────────────────────────────────────────┘
```

### UX rules

- **"An Quẻ" không yêu cầu URL** — nếu không có link hoặc chưa chọn đội, vẫn chạy phân tích quẻ thông thường (match_context = "")
- **Checkbox mutex**: chọn A → B bị `disabled`; bỏ chọn A → B re-enable
- **"Lấy trận" button** bị disabled khi input rỗng; hiện spinner/status khi đang fetch
- **Bảng quẻ** ẩn cho đến khi An Quẻ được bấm lần đầu
- **RAG section** ẩn cho đến khi An Quẻ có kết quả; hiện loading state trong mỗi cột khi pipeline đang chạy
- **2 cột Gemini / Grok**: mỗi cột là `child_window` scrollable riêng, width 50/50
- Nếu Grok lỗi (timeout, API error): cột Grok hiện thông báo lỗi màu đỏ, cột Gemini không bị ảnh hưởng

---

## 5. Kiến trúc chi tiết

### 5.1 `GrokLLMAdapter` (`src/enrichment/grok_llm_adapter.py`)

Implement Protocol `LLMClient` (defined in `src/iching/rag/chain.py`) dựa trên `GrokClient`:

```python
class GrokLLMAdapter:
    def __init__(self, grok_client: GrokClient) -> None:
        self._client = grok_client
        self._model: str | None = None  # cached sau lần gọi đầu

    async def complete(self, prompt: str) -> str:
        if self._model is None:
            self._model = await self._client.get_latest_model()
        return await self._client.chat_complete(
            model=self._model,
            messages=[{"role": "user", "content": prompt}],
        )
```

- Model được cache sau lần resolve đầu tiên (tránh gọi `/v1/models` mỗi prompt)
- Không có retry riêng — `GrokClient` đã có `max_retries` nội bộ

### 5.2 `_MatchAwareRAGChain` (nội bộ trong `iching.py`)

Subclass `_NonStreamingRAGChain` từ `src/iching/filter.py`, override 2 method:

```python
class _MatchAwareRAGChain(_NonStreamingRAGChain):
    def __init__(self, *, match_context: str = "", **kwargs):
        super().__init__(**kwargs)
        self._match_context = match_context

    def _build_prompt(self, hexagram, topic_docs, step, prior_context) -> str:
        base = super()._build_prompt(hexagram, topic_docs, step, prior_context)
        if not self._match_context:
            return base
        return f"=== NGỮ CẢNH TRẬN ĐẤU ===\n{self._match_context}\n\n" + base

    async def _synthesize(self, hexagram, accumulated_context) -> str:
        if self._match_context:
            accumulated_context = (
                f"=== NGỮ CẢNH TRẬN ĐẤU ===\n{self._match_context}\n\n"
                + accumulated_context
            )
        return await super()._synthesize(hexagram, accumulated_context)
```

`match_context` format: `"Trận: {home} vs {away}. Đội phân tích: {selected_team}."`

Khi không có URL hoặc không chọn đội → `match_context = ""` → không có sự khác biệt với `_NonStreamingRAGChain`.

### 5.3 `IChingPanel` (`src/gui/panels/iching.py`)

Constructor nhận:

```python
class IChingPanel(BasePanel):
    def __init__(
        self,
        bus: AppEventBus,
        gemini_client: LLMClient | None,      # iching_llm_client từ __main__
        grok_client: GrokClient | None,        # shared_grok_client từ __main__
        market_lookup: PolymarketMarketLookup | None = None,
    ) -> None:
```

- Nếu `gemini_client is None`: cột Gemini hiện thông báo "Chưa cấu hình Gemini API"
- Nếu `grok_client is None`: cột Grok hiện thông báo "Chưa cấu hình Grok API"
- Nếu cả hai đều None: button "An Quẻ" vẫn hoạt động nhưng RAG section bị ẩn

### 5.4 Hexagram rendering

Port nguyên từ `test_an_que.py`:

- `prepare_hexagram()` → random `lines: list[int]`, `moving: list[bool]`
- `an_que(lines, moving)` → `IChingResult`
- `create_hexagram_image(grouped, filename)` → render ảnh PNG → load vào DPG texture
- `_render_result(result)` logic: bảng Quẻ Phải (Hào / T/Ứ / Lục Thần / Can Chi / P.Thần / T.K), bảng Quẻ Trái, bảng V-S / T.S-Ngày / T.S-Tháng
- Tag prefix đổi từ `p_`, `t_`, `vsp_`, `vst_` → `iq_p_`, `iq_t_`, `iq_vsp_`, `iq_vst_` để tránh xung đột với DPG item tags từ script cũ nếu chạy song song

### 5.5 Dual pipeline execution

```python
async def _run_dual_pipeline(self, result: IChingResult, match_context: str) -> None:
    # Cả hai chain dùng _CASINO_STEP_IDS (betting mode mặc định)
    gemini_chain = _MatchAwareRAGChain(
        knowledge_dir=_BETTING_KNOWLEDGE_DIR,
        llm_client=self._gemini_client,
        base_knowledge_dir=KNOWLEDGE_DIR,
        allowed_step_ids=_CASINO_STEP_IDS,
        match_context=match_context,
    )
    grok_chain = _MatchAwareRAGChain(
        knowledge_dir=_BETTING_KNOWLEDGE_DIR,
        llm_client=GrokLLMAdapter(self._grok_client),
        base_knowledge_dir=KNOWLEDGE_DIR,
        allowed_step_ids=_CASINO_STEP_IDS,
        match_context=match_context,
    )

    gemini_result, grok_result = await asyncio.gather(
        gemini_chain.run(result),
        grok_chain.run(result),
        return_exceptions=True,
    )
    # render từng cột, xử lý exception riêng
```

Chạy trong `threading.Thread(target=lambda: asyncio.run(...), daemon=True)` để không block DPG render loop, giống pattern của `test_an_que.py` và `ManualSignalPanel`.

### 5.6 Verdict display

Sau khi chain hoàn thành, gọi thêm 1 LLM call để lấy YES/NO (giống `IChingFilter`):

```python
verdict_prompt = (
    f"Dựa trên phân tích quẻ I Ching dưới đây"
    + (f" cho trận {match_context}" if match_context else "")
    + ", hãy đưa ra kết luận CUỐI CÙNG:\n\n"
    + chain_result.final_interpretation
    + "\n\nChỉ trả lời đúng 1 từ: YES hoặc NO."
)
```

Verdict được render với màu:
- `YES` → xanh lá `(60, 220, 100)` + label "NÊN ĐẶT CƯỢC"
- `NO` → đỏ `(255, 80, 80)` + label "KHÔNG NÊN ĐẶT CƯỢC"
- Lỗi/timeout → vàng `(255, 215, 0)` + label "KHÔNG XÁC ĐỊNH"

---

## 6. Wiring trong `__main__.py`

```python
from src.gui.panels import iching

PANEL_REGISTRY["iching"] = iching.IChingPanel(
    bus=bus,
    gemini_client=iching_llm_client,   # đã có sẵn
    grok_client=shared_grok_client,    # đã có sẵn
    market_lookup=market_lookup,       # đã có sẵn
)
```

`iching_llm_client` và `shared_grok_client` đã được khởi tạo trước đó trong `main()`, không cần thêm bất kỳ credential mới nào.

---

## 7. Xử lý lỗi

| Tình huống | Hành vi |
|---|---|
| Link không phải Polymarket | Status "Link không hợp lệ", không fetch |
| Fetch link thất bại (network) | Status "Lỗi: không lấy được thông tin trận" |
| `prepare_hexagram()` lỗi | Status lỗi, không chạy RAG |
| Gemini timeout | Cột Gemini: "Lỗi kết nối Gemini" (màu đỏ), Grok không bị ảnh hưởng |
| Grok timeout/lỗi | Cột Grok: "Lỗi kết nối Grok" (màu đỏ), Gemini không bị ảnh hưởng |
| Cả 2 lỗi | Cả 2 cột hiện lỗi, bảng quẻ vẫn hiển thị |

---

## 8. Không nằm trong scope

- Không thêm betting mode selector (mặc định dùng `_CASINO_STEP_IDS` — chế độ đánh bạc/betting)
- Không lưu lịch sử quẻ
- Không export kết quả
- Không thêm date mode selector (luôn dùng ngày hiện tại `an_que(lines, moving)`)
- Không sửa `IChingFilter` (production code giữ nguyên)
- Không xóa `scripts/test_an_que.py`
