# Design Spec: I Ching Unified App (An Quẻ + Dự Đoán)

**Date:** 2026-03-24
**Status:** Approved
**File affected:** `scripts/test_an_que.py`
**File deleted:** `src/iching/gui.py`

---

## 1. Overview

Merge `scripts/test_an_que.py` (An Quẻ input + hexagram tables) and `src/iching/gui.py`
(OCR-based betting prediction via Gemini RAG) into a single unified DearPyGUI application
with two tabs. A new **"Gửi sang Dự đoán"** button transfers the structured `IChingResult`
from Tab 1 directly to Tab 2, bypassing OCR entirely. The existing upload-image flow in Tab 2
is preserved alongside the new path. `src/iching/gui.py` is **deleted** after migration.

---

## 2. Window & Module-level State

### Window constants (updated from current values)

| Constant | Old value | New value |
|---|---|---|
| `WIN_W` | 1100 | 1200 |
| `WIN_H` | 1010 | 1060 |
| Viewport | `WIN_W+20` × `WIN_H+40` | same formula |

Note: `WIN_W` is also used as the `wrap` width for `err_short` / `err_traceback`; updating it
intentionally widens the error text area.

### Module-level variables (full list including new additions)

```python
# ── existing ────────────────────────────────────────────────────
_large_font: int | None = None        # 36px font handle for verdict text

# ── new ─────────────────────────────────────────────────────────
_last_result:    IChingResult | None = None  # last result from Tab 1 _on_submit()
_shared_result:  IChingResult | None = None  # result transferred to Tab 2
_predict_image_path: str = ""                # file path selected in Tab 2 file picker
```

`_predict_source` is **not** a module-level variable; source is always read live from
`dpg.get_value("predict_source_radio")` to keep a single source of truth.

---

## 3. New imports (added to top of `test_an_que.py`)

```python
import asyncio
import os
import threading
from dotenv import find_dotenv, load_dotenv
from src.iching._config import KNOWLEDGE_DIR
from src.iching.core.result_extractor import IChingResultExtractor
from src.iching.rag.chain import ChainResult, RAGChain, StepResult
from src.iching.rag.knowledge_loader import KnowledgeLoader, ReasoningStep

BETTING_KNOWLEDGE_DIR = KNOWLEDGE_DIR / "predict" / "betting"
load_dotenv(find_dotenv(usecwd=True))
```

Also port `_BETTING_MODES` dict and `_StreamingRAGChain` class unchanged from `gui.py`.

`_all_steps: list[ReasoningStep] = []` — existing module-level list, populated inside
`_build_predict_tab()` (see Section 6.5).

---

## 4. Font Registry

Single `_load_font()` function — merged from both files. Loads 16px default **and** 36px
large font (needed for verdict display in Tab 2).

```python
def _load_font() -> None:
    global _large_font
    candidates = [
        "C:/Windows/Fonts/arial.ttf",
        "C:/Windows/Fonts/segoeui.ttf",
        "C:/Windows/Fonts/tahoma.ttf",
    ]
    with dpg.font_registry():
        for path in candidates:
            if Path(path).exists():
                try:
                    with dpg.font(path, 16) as default_font:
                        dpg.add_font_range_hint(dpg.mvFontRangeHint_Default)
                        dpg.add_font_range_hint(dpg.mvFontRangeHint_Vietnamese)
                        dpg.add_font_range(0x2600, 0x26FF)
                        dpg.add_font_range(0x25A0, 0x25FF)
                    with dpg.font(path, 36) as large_font:
                        dpg.add_font_range_hint(dpg.mvFontRangeHint_Default)
                        dpg.add_font_range_hint(dpg.mvFontRangeHint_Vietnamese)
                    dpg.bind_font(default_font)
                    _large_font = large_font   # store for later bind
                    return
                except Exception:
                    continue
```

After `_build_ui()`, bind the large font:
```python
if _large_font is not None:
    dpg.bind_item_font("pd_verdict_text", _large_font)
```

---

## 5. Tab 1 — "⚊ An Quẻ"

Layout is **unchanged** except for two modifications:

### 5.1 Modified: `_on_submit()`

`_on_submit()` is **modified** (not left unchanged). After a successful `an_que()` call:

```python
def _on_submit() -> None:
    global _last_result          # ← new global declaration
    ...
    try:
        result = an_que(lines, moving)
        _last_result = result    # ← new: store for transfer
        _render_result(result)
        dpg.show_item("btn_send_to_predict")   # ← new: reveal transfer button
    except Exception as exc:
        _render_error(exc)
```

### 5.2 New button: "▶ Gửi sang Dự đoán"

Added to `_build_input_panel()` in the horizontal group alongside the existing `[ An Quẻ ]`
button:

```python
dpg.add_button(
    label="▶ Gửi sang Dự đoán",
    tag="btn_send_to_predict",
    callback=_on_send_to_predict,
    width=180,
    height=34,
    show=False,   # hidden until an_que() succeeds
)
```

### 5.3 New callback: `_on_send_to_predict()`

```python
def _on_send_to_predict() -> None:
    global _shared_result        # ← global declaration required
    _shared_result = _last_result
    _refresh_predict_summary()   # update summary panel in Tab 2
    dpg.set_value("predict_source_radio", "Từ An Quẻ")
    _apply_predict_source("Từ An Quẻ")   # show/hide panels + enable button
    dpg.set_value("main_tabs", "tab_du_doan")   # switch to Tab 2
```

### 5.4 `"main_window"` tag

The merged app uses **one** `dpg.window(tag="main_window")`. The `gui.py` version of
`main_window` is **dropped**; only `test_an_que.py`'s window survives, now containing a
`dpg.tab_bar` at the top level.

---

## 6. Tab 2 — "★ Dự Đoán"

Built by a new function `_build_predict_tab()` called from `_build_ui()`.

### 6.1 Source selector

```python
dpg.add_radio_button(
    items=["Từ An Quẻ", "Upload ảnh"],
    tag="predict_source_radio",
    horizontal=True,
    default_value="Từ An Quẻ",
    callback=lambda s, a, u: _apply_predict_source(a),
)
```

### 6.2 `_apply_predict_source(source: str)`

Called both from the radio callback and from `_on_send_to_predict()`.

```python
def _apply_predict_source(source: str) -> None:
    if source == "Từ An Quẻ":
        dpg.show_item("grp_predict_summary")
        dpg.hide_item("grp_predict_file")
        # enable Dự đoán only if result is available
        enabled = _shared_result is not None
        dpg.configure_item("predict_run_btn", enabled=enabled)
    else:  # "Upload ảnh"
        dpg.hide_item("grp_predict_summary")
        dpg.show_item("grp_predict_file")
        # enable Dự đoán only if file is selected
        enabled = bool(_predict_image_path)
        dpg.configure_item("predict_run_btn", enabled=enabled)
```

### 6.3 Summary Panel — "Từ An Quẻ" mode

Group `tag="grp_predict_summary"`. Contains read-only labels updated by
`_refresh_predict_summary()`:

| Tag | Content |
|---|---|
| `"lbl_predict_badge"` | `"✓ Đã nhận quẻ từ An Quẻ"` (green) or `"⚠ Chưa có quẻ — hãy chạy An Quẻ trước"` (yellow) |
| `"lbl_predict_summary_nhat"` | `f"Nhật Thần: {r.nhat_than}   Nguyệt Lệnh: {r.nguyet_lenh}"` |
| `"lbl_predict_summary_the_ung"` | `f"Thế: Hào {r.the_vi_tri}   Ứng: Hào {r.ung_vi_tri}"` |
| `"lbl_predict_summary_dong"` | `f"Hào động: {dong_list}"` where `dong_list` = comma-joined hào numbers with `is_dong=True` |

### 6.4 `_refresh_predict_summary()`

```python
def _refresh_predict_summary() -> None:
    r = _shared_result
    if r is None:
        dpg.set_value("lbl_predict_badge", "⚠ Chưa có quẻ — hãy chạy An Quẻ trước")
        dpg.configure_item("lbl_predict_badge", color=(255, 215, 0))
        dpg.set_value("lbl_predict_summary_nhat", "")
        dpg.set_value("lbl_predict_summary_the_ung", "")
        dpg.set_value("lbl_predict_summary_dong", "")
    else:
        dpg.set_value("lbl_predict_badge", "✓ Đã nhận quẻ từ An Quẻ")
        dpg.configure_item("lbl_predict_badge", color=(60, 220, 100))
        dpg.set_value("lbl_predict_summary_nhat",
            f"Nhật Thần: {r.nhat_than}   Nguyệt Lệnh: {r.nguyet_lenh}")
        dpg.set_value("lbl_predict_summary_the_ung",
            f"Thế: Hào {r.the_vi_tri}   Ứng: Hào {r.ung_vi_tri}")
        dong_nums = [str(h.hao) for h in r.que_phai if h.is_dong]
        dpg.set_value("lbl_predict_summary_dong",
            f"Hào động: {', '.join(dong_nums) or 'không có'}")
```

### 6.5 File Picker — "Upload ảnh" mode

Group `tag="grp_predict_file"` (hidden by default):

```python
dpg.add_button(label="Chọn ảnh",
    callback=lambda: dpg.show_item("file_dialog_predict"))
dpg.add_text("Chưa chọn file", tag="predict_file_label")
```

File dialog tag: `"file_dialog_predict"` (renamed from `gui.py`'s `"file_dialog"` to avoid
collision with any future use).

Callback `_on_predict_file_selected()`:

```python
def _on_predict_file_selected(sender, app_data) -> None:
    global _predict_image_path    # ← global declaration required
    path = app_data.get("file_path_name", "")
    if path:
        _predict_image_path = path
        dpg.set_value("predict_file_label", Path(path).name)
        dpg.configure_item("predict_run_btn", enabled=True)
```

### 6.6 Shared controls

```python
dpg.add_combo(tag="predict_mode_combo", items=list(_BETTING_MODES.keys()),
              default_value="Tất cả", callback=_on_predict_mode_changed, width=200)
dpg.add_button(label="▶ Dự đoán", tag="predict_run_btn",
               callback=_on_predict_run_clicked, enabled=False, width=120)
dpg.add_text("Trạng thái: Đang chờ...", tag="predict_status")
```

`_on_predict_mode_changed` is **not needed** — DearPyGUI already persists the combo value
internally. `mode` is always read live via `dpg.get_value("predict_mode_combo")` in
`_on_predict_run_clicked()`, consistent with the single-source-of-truth principle applied
to the source radio. No `_predict_mode` module-level variable is introduced.

### 6.7 `_all_steps` population

Inside `_build_predict_tab()`:

```python
global _all_steps
try:
    loader = KnowledgeLoader(BETTING_KNOWLEDGE_DIR)
    _all_steps = loader.load_steps()
except Exception:
    _all_steps = []
```

The RAG step groups are then built dynamically from `_all_steps` (same pattern as
`gui.py` lines 400-407), using `"pd_"` prefixed tags:

```python
for step in _all_steps:
    with dpg.group(tag=f"pd_step_group_{step.step_id}", show=False):
        dpg.add_text(f"▌ Bước {step.step_id} — {step.topic}", color=(255, 215, 0))
        dpg.add_text("", tag=f"pd_step_text_{step.step_id}", wrap=WIN_W - 40)
        dpg.add_spacer(height=10)
```

### 6.8 RAG output tags (all prefixed `"pd_"` — no collision with existing tags)

| Tag | Purpose |
|---|---|
| `"pd_step_group_{step_id}"` | Per-step collapsible group |
| `"pd_step_text_{step_id}"` | Per-step reasoning text |
| `"pd_synthesis_sep"` | Separator before synthesis |
| `"pd_synthesis_label"` | "══ TỔNG HỢP ══" label |
| `"pd_synthesis_text"` | Final interpretation text |
| `"pd_verdict_sep"` | Separator before verdict |
| `"pd_verdict_label"` | "══ KẾT LUẬN ══" label |
| `"pd_verdict_text"` | YES / NO (36px font) |
| `"pd_verdict_sub"` | "NÊN ĐẶT CƯỢC" / "KHÔNG NÊN ĐẶT CƯỢC" |

---

## 7. Pipeline Logic (Tab 2)

### `_on_predict_run_clicked()`

```python
def _on_predict_run_clicked() -> None:
    source = dpg.get_value("predict_source_radio")
    mode   = dpg.get_value("predict_mode_combo")
    # reset output tags
    _reset_predict_output()
    dpg.configure_item("predict_run_btn", enabled=False)
    dpg.set_value("predict_status", "Trạng thái: Đang khởi động...")

    if source == "Từ An Quẻ":
        if _shared_result is None:
            dpg.set_value("predict_status", "Lỗi: Chưa có quẻ từ An Quẻ.")
            dpg.configure_item("predict_run_btn", enabled=True)
            return
        threading.Thread(
            target=lambda: asyncio.run(_run_pipeline_direct(_shared_result, mode)),
            daemon=True,
        ).start()
    else:
        if not _predict_image_path or not Path(_predict_image_path).exists():
            dpg.set_value("predict_status", "Lỗi: Chưa chọn file hoặc file không tồn tại.")
            dpg.configure_item("predict_run_btn", enabled=True)
            return
        threading.Thread(
            target=lambda: asyncio.run(_run_pipeline_from_image(_predict_image_path, mode)),
            daemon=True,
        ).start()
```

### `_run_pipeline_direct(iching_result, mode)` — skips OCR

```python
async def _run_pipeline_direct(iching_result: IChingResult, mode: str) -> None:
    api_key = os.environ.get("GEMINI_TEXT_API_KEY", "")
    allowed_ids = _BETTING_MODES.get(mode)
    active_steps = _all_steps if allowed_ids is None \
                   else [s for s in _all_steps if s.step_id in allowed_ids]
    total = len(active_steps)
    dpg.set_value("predict_status", f"Chạy RAG [{mode}] — {total} bước...")

    def on_step_done(idx, step):
        dpg.configure_item(f"pd_step_group_{step.step_id}", show=True)
        dpg.set_value(f"pd_step_text_{step.step_id}", step.reasoning)
        dpg.set_value("predict_status",
            f"Trạng thái: [{mode}] Bước {idx+1}/{total} — {step.topic}")

    def on_chain_done(chain_result):
        dpg.configure_item("pd_synthesis_sep",   show=True)
        dpg.configure_item("pd_synthesis_label", show=True)
        dpg.configure_item("pd_synthesis_text",
            default_value=chain_result.final_interpretation, show=True)
        dpg.set_value("predict_status", "Trạng thái: Đang rút ra kết luận YES/NO...")

    try:
        chain = _StreamingRAGChain(
            knowledge_dir=BETTING_KNOWLEDGE_DIR,
            gemini_api_key=api_key,
            base_knowledge_dir=KNOWLEDGE_DIR,
            allowed_step_ids=allowed_ids,
            on_step_done=on_step_done,
            on_chain_done=on_chain_done,
        )
        chain_result = await chain.run(iching_result)
    except Exception as exc:
        err_str = str(exc)
        msg = ("Lỗi mạng: Không kết nối được Gemini API."
               if ("10060" in err_str or "timed out" in err_str.lower() or "WinError" in err_str)
               else f"Lỗi RAG: {exc}")
        dpg.set_value("predict_status", msg)
        dpg.configure_item("predict_run_btn", enabled=True)
        return

    # Verdict YES/NO
    # chain.gemini is a GeminiTextClient (src/iching/rag/chain.py line 47)
    # with async def complete(prompt: str) -> str — safe to reuse after chain.run()
    try:
        verdict_prompt = (
            f"Dựa trên phân tích quẻ I Ching (loại cược: {mode}) dưới đây, "
            "hãy đưa ra kết luận CUỐI CÙNG cho quyết định đặt cược:\n\n"
            f"{chain_result.final_interpretation}\n\n"
            "Chỉ trả lời đúng 1 từ: YES hoặc NO."
        )
        raw = await chain.gemini.complete(verdict_prompt)
        verdict = "YES" if "YES" in raw.upper() else "NO"
    except Exception:
        verdict = "?"

    _show_predict_verdict(verdict)
    dpg.set_value("predict_status", f"Trạng thái: Hoàn thành! [{mode}]")
    dpg.configure_item("predict_run_btn", enabled=True)
```

### `_run_pipeline_from_image(image_path, mode)` — OCR path

```python
async def _run_pipeline_from_image(image_path: str, mode: str) -> None:
    api_key = os.environ.get("GEMINI_TEXT_API_KEY", "")
    dpg.set_value("predict_status", "Trạng thái: Đang OCR ảnh bằng Gemini...")
    try:
        extractor = IChingResultExtractor(api_key=api_key)
        iching_result = extractor.extract_from_image(image_path)
    except Exception as exc:
        dpg.set_value("predict_status", f"Lỗi OCR: {exc}")
        dpg.configure_item("predict_run_btn", enabled=True)
        return
    if iching_result is None:
        dpg.set_value("predict_status", "Lỗi: Không đọc được quẻ từ ảnh.")
        dpg.configure_item("predict_run_btn", enabled=True)
        return
    await _run_pipeline_direct(iching_result, mode)
```

### `_show_predict_verdict(verdict: str)`

Adapted from `gui.py _show_verdict()` — uses `pd_verdict_*` tags:

```python
def _show_predict_verdict(verdict: str) -> None:
    if verdict == "YES":
        color, label = (60, 220, 100), "NÊN ĐẶT CƯỢC"
    elif verdict == "NO":
        color, label = (255, 80, 80), "KHÔNG NÊN ĐẶT CƯỢC"
    else:
        color, label = (255, 215, 0), "KHÔNG XÁC ĐỊNH"
    dpg.configure_item("pd_verdict_sep",   show=True)
    dpg.configure_item("pd_verdict_label", show=True)
    dpg.configure_item("pd_verdict_text",  default_value=verdict, color=color, show=True)
    dpg.configure_item("pd_verdict_sub",   default_value=label,   color=color, show=True)
```

### `_reset_predict_output()`

Hides all `pd_*` output elements and clears step texts before each new run:

```python
def _reset_predict_output() -> None:
    for step in _all_steps:
        dpg.configure_item(f"pd_step_group_{step.step_id}", show=False)
        dpg.set_value(f"pd_step_text_{step.step_id}", "")
    for tag in ("pd_synthesis_sep","pd_synthesis_label","pd_synthesis_text",
                "pd_verdict_sep","pd_verdict_label","pd_verdict_text","pd_verdict_sub"):
        dpg.configure_item(tag, show=False)
    dpg.set_value("pd_synthesis_text", "")
    dpg.set_value("pd_verdict_text", "")
    dpg.set_value("pd_verdict_sub", "")
```

---

## 8. `_build_ui()` top-level structure

```python
def _build_ui() -> None:
    with dpg.window(tag="main_window", label="I Ching", no_close=True,
                    width=WIN_W, height=WIN_H):
        with dpg.tab_bar(tag="main_tabs"):
            with dpg.tab(label="⚊ An Quẻ", tag="tab_an_que"):
                _build_an_que_tab()    # existing content refactored into function
            with dpg.tab(label="★ Dự Đoán", tag="tab_du_doan"):
                _build_predict_tab()   # new function porting gui.py content
```

The existing panel builders are wrapped by a new `_build_an_que_tab()` function — their
internal code is unchanged. Skeleton (ordered calls):

```python
def _build_an_que_tab() -> None:
    # TOP: Input (left) | Images (right)
    with dpg.group(horizontal=True):
        with dpg.child_window(width=400, height=250, border=False, ...):
            _build_input_panel()          # includes new btn_send_to_predict
        with dpg.child_window(width=-1, height=250, border=False, ...):
            _build_image_panel()
    dpg.add_separator()
    dpg.add_spacer(height=4)
    # Nhật thần / Nguyệt lệnh / Ngâm labels
    with dpg.group(horizontal=True):
        dpg.add_text("Nhật thần:   —", tag="lbl_nhat_than",   ...)
        dpg.add_text("Nguyệt lệnh: —", tag="lbl_nguyet_lenh", ...)
        dpg.add_text("", tag="lbl_ngan", ...)
    dpg.add_spacer(height=4)
    # BOTTOM: Quẻ Phải | Quẻ Trái tables
    with dpg.group(horizontal=True):
        with dpg.child_window(width=534, height=225, border=True, ...):
            _build_table_phai()
        dpg.add_spacer(width=4)
        with dpg.child_window(width=-1, height=225, border=True, ...):
            _build_table_trai()
    dpg.add_spacer(height=4)
    # V-S tables
    with dpg.group(horizontal=True):
        with dpg.child_window(width=534, height=225, border=True, ...):
            _build_table_vs_phai()
        dpg.add_spacer(width=4)
        with dpg.child_window(width=-1, height=225, border=True, ...):
            _build_table_vs_trai()
    dpg.add_spacer(height=6)
    dpg.add_separator()
    # Error box (hidden by default)
    with dpg.group(tag="error_group", show=False):
        dpg.add_text("", tag="err_short",     ...)
        dpg.add_text("", tag="err_traceback", ...)
```

---

## 9. File Deletion

`src/iching/gui.py` is **deleted** after migration.

Pre-deletion check (should return no matches):
```
grep -r "from src.iching.gui" src/
grep -r "from src.iching import.*gui" src/
```

Also rename any occurrence of `"file_dialog"` tag from `gui.py` to `"file_dialog_predict"`.

---

## 10. Out of Scope

- No changes to `src/iching/core/`, `src/iching/rag/`, or any other module
- No changes to `IChingResult` data model
- No new external dependencies
- No changes to `_BETTING_MODES` logic
- `gui.py`'s FONT_PATHS-based font loading (from `_config`) is **not** ported;
  hardcoded Windows paths are kept consistent with the existing `test_an_que.py` approach
