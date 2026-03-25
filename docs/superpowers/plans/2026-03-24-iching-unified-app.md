# I Ching Unified App Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Merge `src/iching/gui.py` (OCR/RAG betting prediction) into `scripts/test_an_que.py` as a second DearPyGUI tab "★ Dự Đoán", adding a structured-data transfer button from Tab 1, then delete `gui.py`.

**Architecture:** Single-file DearPyGUI script with two `dpg.tab` panels inside one `dpg.tab_bar`. All new state lives in module-level variables (`_last_result`, `_shared_result`, `_predict_image_path`, `_large_font`). Pipeline runs in daemon threads via `asyncio.run()`. All Tab 2 DPG tags are prefixed `"pd_"` to prevent collision with Tab 1 tags.

**Tech Stack:** Python 3.11+, dearpygui, asyncio, threading, dotenv, src.iching.rag (RAGChain, KnowledgeLoader), src.iching.core (IChingResult, IChingResultExtractor)

---

## File Map

| Action | Path |
|---|---|
| Modify | `scripts/test_an_que.py` |
| Delete | `src/iching/gui.py` |

All changes are confined to these two files. No other files are touched.

---

## Syntax-check command (use after every task)

```bash
python -m py_compile scripts/test_an_que.py && echo "OK"
```

Expected output: `OK`

---

## Task 1: Add New Imports and Update Window Constants

**Files:**
- Modify: `scripts/test_an_que.py:1-45`

### Context

The current top-of-file block (lines 1–45) sets `WIN_W = 1100`, `WIN_H = 1010` and has no asyncio/threading/RAG imports. We need to:
1. Widen the window to fit the tab bar.
2. Import everything Tab 2 needs so later tasks can reference them.

The `_all_steps` list must be declared as module-level so `_build_predict_tab()` can populate it and the pipeline functions can read it.

- [ ] **Step 1: Update `WIN_W` and `WIN_H` constants**

In `scripts/test_an_que.py`, find lines 39–40:
```python
WIN_W  = 1100
WIN_H  = 1010
```
Change to:
```python
WIN_W  = 1200
WIN_H  = 1060
```

- [ ] **Step 2: Add new imports after the existing import block**

After line 21 (`import dearpygui.dearpygui as _dpg  # type: ignore[import-untyped]`), the file immediately jumps to the Protocol definition. We want to insert the new imports right after the existing `from pathlib import Path` line (currently line 16).

Find this block:
```python
import sys
import traceback as tb
from pathlib import Path
from typing import TYPE_CHECKING, Any, Protocol, cast
```

Replace with:
```python
import asyncio
import os
import sys
import threading
import traceback as tb
from pathlib import Path
from typing import TYPE_CHECKING, Any, Protocol, cast

from dotenv import find_dotenv, load_dotenv
```

- [ ] **Step 3: Add `load_dotenv` call and module-level `_all_steps` after the `sys.path` block**

Find this line (around line 36):
```python
_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))
```

Replace with:
```python
_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

load_dotenv(find_dotenv(usecwd=True))

from src.iching._config import KNOWLEDGE_DIR  # noqa: E402
from src.iching.core.result_extractor import IChingResultExtractor  # noqa: E402
from src.iching.rag.chain import ChainResult, RAGChain, StepResult  # noqa: E402
from src.iching.rag.knowledge_loader import KnowledgeLoader, ReasoningStep  # noqa: E402

BETTING_KNOWLEDGE_DIR = KNOWLEDGE_DIR / "predict" / "betting"
```

- [ ] **Step 4: Add module-level state variables**

Find this line (currently around line 39):
```python
WIN_W  = 1200
WIN_H  = 1060
```

Add the following immediately after `WIN_H = 1060`:
```python

# ── Module-level shared state ─────────────────────────────────────
_large_font: "int | None" = None          # 36px font handle (loaded in _load_font)
_last_result: "IChingResult | None" = None   # last result from Tab 1
_shared_result: "IChingResult | None" = None # result transferred to Tab 2
_predict_image_path: str = ""             # file path selected in Tab 2
_all_steps: "list[ReasoningStep]" = []    # populated inside _build_predict_tab()
```

> Note: string-quoted type annotations are used for forward-compatibility since `IChingResult` and `ReasoningStep` are not imported at module load under `TYPE_CHECKING`.

- [ ] **Step 5: Syntax-check**

```bash
python -m py_compile scripts/test_an_que.py && echo "OK"
```
Expected: `OK`

- [ ] **Step 6: Commit**

```bash
git add scripts/test_an_que.py
git commit -m "feat(unified-app): add imports, widen window, add shared state vars"
```

---

## Task 2: Port `_BETTING_MODES` Dict and `_StreamingRAGChain` Class

**Files:**
- Modify: `scripts/test_an_que.py` (add new section after `_ICON_SPECS`)

### Context

`_BETTING_MODES` and `_StreamingRAGChain` are currently in `src/iching/gui.py` (lines 51–164). They are copied verbatim — no logic changes, only the destination file changes.

- [ ] **Step 1: Add `_BETTING_MODES` dict**

Find the end of `_ICON_SPECS` dict (the closing `}` after `"ico_trai"` entry, around line 66). After that `}`, add:

```python

# ── Betting mode → allowed step_id sets (None = all steps) ───────
_BETTING_MODES: dict[str, "set[str] | None"] = {
    "Tất cả":          None,
    "Đánh bạc (Casino)": {
        "tong-quan",
        "tai-o-the-cung",
        "tai-o-ung-cung",
        "tai-dong-sinh-nguoi-khac",
        "quan-huynh-cung-dong",
    },
    "Đua ngựa": {
        "tong-quan",
        "tai-o-the-cung",
        "tai-o-ung-cung",
        "tai-dong-sinh-nguoi-khac",
        "quan-huynh-cung-dong",
        "dua-ngua-xep-hang",
    },
    "Xổ số / Vé số": {
        "tong-quan",
        "tai-o-the-cung",
        "tai-o-ung-cung",
        "tai-dong-sinh-nguoi-khac",
        "quan-huynh-cung-dong",
        "xo-so-ve-so",
        "tim-ma-so",
    },
}
```

- [ ] **Step 2: Add `_StreamingRAGChain` class**

After `_BETTING_MODES`, add:

```python

# ── Streaming RAGChain (ported from src/iching/gui.py) ───────────
from typing import Callable  # noqa: E402 (may already be imported via TYPE_CHECKING)

class _StreamingRAGChain(RAGChain):
    """RAGChain với per-step callback + optional step filter theo betting mode."""

    def __init__(
        self,
        *,
        on_step_done: "Callable[[int, StepResult], None]",
        on_chain_done: "Callable[[ChainResult], None]",
        allowed_step_ids: "set[str] | None" = None,
        **kwargs: object,
    ) -> None:
        super().__init__(**kwargs)  # type: ignore[arg-type]
        self._on_step_done = on_step_done
        self._on_chain_done = on_chain_done
        self._allowed_step_ids = allowed_step_ids

    async def run(self, iching_result: "IChingResult") -> "ChainResult":
        all_steps = self.loader.load_steps()

        steps_meta = (
            all_steps
            if self._allowed_step_ids is None
            else [s for s in all_steps if s.step_id in self._allowed_step_ids]
        )

        accumulated_context = ""
        results: "list[StepResult]" = []

        for idx, step in enumerate(steps_meta):
            docs = self.loader.load_topic(step.file)
            prompt = self._build_prompt(iching_result, docs, step, accumulated_context)
            response = await self.gemini.complete(prompt)
            step_result = StepResult(step.step_id, step.topic, response)
            results.append(step_result)
            accumulated_context += f"\n### {step.topic}\n{response}\n"
            self._on_step_done(idx, step_result)

        final = await self._synthesize(iching_result, accumulated_context)
        chain_result = ChainResult(
            steps=results,
            final_interpretation=final,
            hexagram_context=iching_result.to_dict(),
        )
        self._on_chain_done(chain_result)
        return chain_result
```

> Note: `Callable` may already be in the existing `from typing import` line. Check before adding — if it's already imported, remove the extra import. The existing line is `from typing import TYPE_CHECKING, Any, Protocol, cast` — `Callable` is not there, so add it to that line instead of a separate import.

- [ ] **Step 2b: Add `Callable` to the existing typing import**

Find:
```python
from typing import TYPE_CHECKING, Any, Protocol, cast
```
Replace with:
```python
from typing import TYPE_CHECKING, Any, Callable, Protocol, cast
```

Then remove the `from typing import Callable` line you added in Step 2.

- [ ] **Step 3: Syntax-check**

```bash
python -m py_compile scripts/test_an_que.py && echo "OK"
```
Expected: `OK`

- [ ] **Step 4: Commit**

```bash
git add scripts/test_an_que.py
git commit -m "feat(unified-app): port _BETTING_MODES and _StreamingRAGChain from gui.py"
```

---

## Task 3: Update `_load_font()` to Also Load 36px Large Font

**Files:**
- Modify: `scripts/test_an_que.py:94-112` (the `_load_font` function)

### Context

The current `_load_font()` only loads a 16px font. Tab 2 needs a 36px font for the YES/NO verdict text. We store the 36px handle in `_large_font` (declared in Task 1).

- [ ] **Step 1: Replace `_load_font()` body**

Find the entire `_load_font` function:
```python
# ── Font (hỗ trợ tiếng Việt) ─────────────────────────────────────
def _load_font() -> None:
    candidates = [
        "C:/Windows/Fonts/arial.ttf",
        "C:/Windows/Fonts/segoeui.ttf",
        "C:/Windows/Fonts/tahoma.ttf",
    ]
    with dpg.font_registry():
        for path in candidates:
            if Path(path).exists():
                try:
                    with dpg.font(path, 16) as loaded_font:
                        dpg.add_font_range_hint(dpg.mvFontRangeHint_Default)
                        dpg.add_font_range_hint(dpg.mvFontRangeHint_Vietnamese)
                        dpg.add_font_range(0x2600, 0x26FF)  # Miscellaneous Symbols: ★ ☆ etc.
                        dpg.add_font_range(0x25A0, 0x25FF)  # Geometric Shapes: ▶ ◆ etc.
                    dpg.bind_font(loaded_font)
                    return
                except Exception:
                    continue
```

Replace with:
```python
# ── Font (hỗ trợ tiếng Việt + 36px verdict) ──────────────────────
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
                    with dpg.font(path, 16) as loaded_font:
                        dpg.add_font_range_hint(dpg.mvFontRangeHint_Default)
                        dpg.add_font_range_hint(dpg.mvFontRangeHint_Vietnamese)
                        dpg.add_font_range(0x2600, 0x26FF)  # Miscellaneous Symbols: ★ ☆ etc.
                        dpg.add_font_range(0x25A0, 0x25FF)  # Geometric Shapes: ▶ ◆ etc.
                    with dpg.font(path, 36) as large_font:
                        dpg.add_font_range_hint(dpg.mvFontRangeHint_Default)
                        dpg.add_font_range_hint(dpg.mvFontRangeHint_Vietnamese)
                    dpg.bind_font(loaded_font)
                    _large_font = large_font
                    return
                except Exception:
                    continue
```

- [ ] **Step 2: Syntax-check**

```bash
python -m py_compile scripts/test_an_que.py && echo "OK"
```
Expected: `OK`

- [ ] **Step 3: Commit**

```bash
git add scripts/test_an_que.py
git commit -m "feat(unified-app): load 36px large font for verdict display"
```

---

## Task 4: Add All New Pipeline Callbacks and Helper Functions

**Files:**
- Modify: `scripts/test_an_que.py` (insert new section after `_on_submit`)

### Context

This task adds all the Tab 2 logic as pure additions (no existing code is changed yet). All functions reference `dpg` tags that will be created in Task 7 (`_build_predict_tab`). Adding them now keeps each commit focused.

Functions to add (in order):
1. `_on_send_to_predict()` — transfer button callback
2. `_apply_predict_source(source)` — show/hide panels based on radio
3. `_refresh_predict_summary()` — update summary labels in Tab 2
4. `_on_predict_file_selected(sender, app_data)` — file dialog callback
5. `_on_predict_run_clicked()` — main run button callback
6. `_run_pipeline_direct(iching_result, mode)` — async RAG without OCR
7. `_run_pipeline_from_image(image_path, mode)` — async OCR + RAG
8. `_show_predict_verdict(verdict)` — update verdict display tags
9. `_reset_predict_output()` — clear all pd_* output tags before new run

- [ ] **Step 1: Locate insertion point**

Find the line after the end of `_on_submit()`:
```python
        except Exception as exc:
            _render_error(exc)


# ── UI builders ──────────────────────────────────────────────────
```

Insert all new functions between `_render_error(exc)` and `# ── UI builders ──`:

- [ ] **Step 2: Add `_on_send_to_predict()`**

```python

# ── Tab 2 callbacks ───────────────────────────────────────────────
def _on_send_to_predict() -> None:
    global _shared_result
    _shared_result = _last_result
    _refresh_predict_summary()
    dpg.set_value("predict_source_radio", "Từ An Quẻ")
    _apply_predict_source("Từ An Quẻ")
    dpg.set_value("main_tabs", "tab_du_doan")
```

- [ ] **Step 3: Add `_apply_predict_source()`**

```python

def _apply_predict_source(source: str) -> None:
    if source == "Từ An Quẻ":
        dpg.show_item("grp_predict_summary")
        dpg.hide_item("grp_predict_file")
        enabled = _shared_result is not None
        dpg.configure_item("predict_run_btn", enabled=enabled)
    else:  # "Upload ảnh"
        dpg.hide_item("grp_predict_summary")
        dpg.show_item("grp_predict_file")
        enabled = bool(_predict_image_path)
        dpg.configure_item("predict_run_btn", enabled=enabled)
```

- [ ] **Step 4: Add `_refresh_predict_summary()`**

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
        dpg.set_value(
            "lbl_predict_summary_nhat",
            f"Nhật Thần: {r.nhat_than}   Nguyệt Lệnh: {r.nguyet_lenh}",
        )
        dpg.set_value(
            "lbl_predict_summary_the_ung",
            f"Thế: Hào {r.the_vi_tri}   Ứng: Hào {r.ung_vi_tri}",
        )
        dong_nums = [str(h.hao) for h in r.que_phai if h.is_dong]
        dpg.set_value(
            "lbl_predict_summary_dong",
            f"Hào động: {', '.join(dong_nums) or 'không có'}",
        )
```

- [ ] **Step 5: Add `_on_predict_file_selected()`**

```python

def _on_predict_file_selected(sender: object, app_data: dict) -> None:
    global _predict_image_path
    path = app_data.get("file_path_name", "")
    if path:
        _predict_image_path = path
        dpg.set_value("predict_file_label", Path(path).name)
        dpg.configure_item("predict_run_btn", enabled=True)
```

- [ ] **Step 6: Add `_on_predict_run_clicked()`**

```python

def _on_predict_run_clicked() -> None:
    source = dpg.get_value("predict_source_radio")
    mode   = dpg.get_value("predict_mode_combo")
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

- [ ] **Step 7: Add `_run_pipeline_direct()`**

```python

async def _run_pipeline_direct(iching_result: "IChingResult", mode: str) -> None:
    api_key = os.environ.get("GEMINI_TEXT_API_KEY", "")
    allowed_ids = _BETTING_MODES.get(mode)
    active_steps = (
        _all_steps if allowed_ids is None
        else [s for s in _all_steps if s.step_id in allowed_ids]
    )
    total = len(active_steps)
    dpg.set_value("predict_status", f"Chạy RAG [{mode}] — {total} bước...")

    def on_step_done(idx: int, step: "StepResult") -> None:
        dpg.configure_item(f"pd_step_group_{step.step_id}", show=True)
        dpg.set_value(f"pd_step_text_{step.step_id}", step.reasoning)
        dpg.set_value(
            "predict_status",
            f"Trạng thái: [{mode}] Bước {idx + 1}/{total} — {step.topic}",
        )

    def on_chain_done(chain_result: "ChainResult") -> None:
        dpg.configure_item("pd_synthesis_sep",   show=True)
        dpg.configure_item("pd_synthesis_label", show=True)
        dpg.configure_item(
            "pd_synthesis_text",
            default_value=chain_result.final_interpretation,
            show=True,
        )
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
        msg = (
            "Lỗi mạng: Không kết nối được Gemini API. Kiểm tra VPN / firewall."
            if ("10060" in err_str or "timed out" in err_str.lower() or "WinError" in err_str)
            else f"Lỗi RAG: {exc}"
        )
        dpg.set_value("predict_status", msg)
        dpg.configure_item("predict_run_btn", enabled=True)
        return

    # Verdict YES/NO
    # chain.gemini is a GeminiTextClient (src/iching/rag/chain.py)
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

- [ ] **Step 8: Add `_run_pipeline_from_image()`**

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

- [ ] **Step 9: Add `_show_predict_verdict()` and `_reset_predict_output()`**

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


def _reset_predict_output() -> None:
    for step in _all_steps:
        dpg.configure_item(f"pd_step_group_{step.step_id}", show=False)
        dpg.set_value(f"pd_step_text_{step.step_id}", "")
    for tag in (
        "pd_synthesis_sep", "pd_synthesis_label", "pd_synthesis_text",
        "pd_verdict_sep", "pd_verdict_label", "pd_verdict_text", "pd_verdict_sub",
    ):
        dpg.configure_item(tag, show=False)
    dpg.set_value("pd_synthesis_text", "")
    dpg.set_value("pd_verdict_text", "")
    dpg.set_value("pd_verdict_sub", "")
```

- [ ] **Step 10: Syntax-check**

```bash
python -m py_compile scripts/test_an_que.py && echo "OK"
```
Expected: `OK`

- [ ] **Step 11: Commit**

```bash
git add scripts/test_an_que.py
git commit -m "feat(unified-app): add Tab 2 pipeline callbacks, async functions, and helpers"
```

---

## Task 5: Modify `_on_submit()` and `_build_input_panel()` for Transfer Button

**Files:**
- Modify: `scripts/test_an_que.py` (`_on_submit` and `_build_input_panel` functions)

### Context

`_on_submit()` must store the result in `_last_result` and reveal the hidden transfer button. `_build_input_panel()` must add the transfer button (hidden until first successful submit).

- [ ] **Step 1: Modify `_on_submit()` — add global + store result + show button**

Find the try/except block inside `_on_submit`:
```python
def _on_submit() -> None:
    from src.iching.core.image_generator import create_hexagram_image
    from src.iching.core.local_builder import an_que
```

Replace the entire function with:
```python
def _on_submit() -> None:
    global _last_result
    from src.iching.core.image_generator import create_hexagram_image
    from src.iching.core.local_builder import an_que

    lines, moving = _read_input()
    _clear_output()

    # Sinh ảnh từ input (độc lập với an_que — luôn chạy dù an_que lỗi)
    try:
        path = create_hexagram_image(_lines_to_grouped(lines, moving), "que_phai.png")
        _update_texture(path, "tex_phai", "img_phai")
    except Exception:
        pass

    try:
        path = create_hexagram_image(_lines_to_grouped_trai(lines, moving), "que_trai.png")
        _update_texture(path, "tex_trai", "img_trai")
    except Exception:
        pass

    try:
        result = an_que(lines, moving)
        _last_result = result
        _render_result(result)
        dpg.show_item("btn_send_to_predict")
    except Exception as exc:
        _render_error(exc)
```

- [ ] **Step 2: Add transfer button to `_build_input_panel()`**

Find the horizontal group at the end of `_build_input_panel()`:
```python
    with dpg.group(horizontal=True):
        dpg.add_spacer(width=6)
        _add_icon_if_exists("ico_submit")
        dpg.add_button(
            label="An Quẻ",
            callback=_on_submit,
            width=140,
            height=34,
        )
```

Replace with:
```python
    with dpg.group(horizontal=True):
        dpg.add_spacer(width=6)
        _add_icon_if_exists("ico_submit")
        dpg.add_button(
            label="An Quẻ",
            callback=_on_submit,
            width=140,
            height=34,
        )
        dpg.add_spacer(width=8)
        dpg.add_button(
            label="▶ Gửi sang Dự đoán",
            tag="btn_send_to_predict",
            callback=_on_send_to_predict,
            width=180,
            height=34,
            show=False,
        )
```

- [ ] **Step 3: Syntax-check**

```bash
python -m py_compile scripts/test_an_que.py && echo "OK"
```
Expected: `OK`

- [ ] **Step 4: Commit**

```bash
git add scripts/test_an_que.py
git commit -m "feat(unified-app): store last result and show transfer button after an_que"
```

---

## Task 6: Add `_build_an_que_tab()` Wrapper Function

**Files:**
- Modify: `scripts/test_an_que.py` (add new function before `_build_ui`)

### Context

`_build_ui()` currently builds everything inline. We need to extract the existing An Quẻ content into `_build_an_que_tab()` so `_build_ui()` can place it inside a `dpg.tab`.

- [ ] **Step 1: Add `_build_an_que_tab()` before the `_build_ui()` definition**

Find the line:
```python
def _build_ui() -> None:
```

Insert this function immediately before it:

```python
def _build_an_que_tab() -> None:
    """Build Tab 1 — ⚊ An Quẻ: all existing hexagram panels."""
    # TOP: Input (left) | Images (right)
    with dpg.group(horizontal=True):
        with getattr(dpg, "child_window")(width=400, height=250, border=False, no_scrollbar=True, no_scroll_with_mouse=True):
            _build_input_panel()
        with getattr(dpg, "child_window")(width=-1, height=250, border=False, no_scrollbar=True, no_scroll_with_mouse=True):
            _build_image_panel()

    dpg.add_separator()
    dpg.add_spacer(height=4)

    # Nhật thần | Nguyệt lệnh | Phản/Phục Ngâm
    with dpg.group(horizontal=True):
        dpg.add_spacer(width=6)
        dpg.add_text("Nhật thần:   —", tag="lbl_nhat_than",   color=_C_NHAT)
        dpg.add_spacer(width=30)
        dpg.add_text("Nguyệt lệnh: —", tag="lbl_nguyet_lenh", color=_C_NGUY)
        dpg.add_spacer(width=30)
        dpg.add_text("", tag="lbl_ngan", color=_C_NGAN)
    dpg.add_spacer(height=4)

    # BOTTOM: Quẻ Phải (left) | Quẻ Trái (right)
    with dpg.group(horizontal=True):
        with getattr(dpg, "child_window")(width=534, height=225, border=True, no_scrollbar=True, no_scroll_with_mouse=True):
            _build_table_phai()
        dpg.add_spacer(width=4)
        with getattr(dpg, "child_window")(width=-1, height=225, border=True, no_scrollbar=True, no_scroll_with_mouse=True):
            _build_table_trai()

    dpg.add_spacer(height=4)

    # V-S tables
    with dpg.group(horizontal=True):
        with getattr(dpg, "child_window")(width=534, height=225, border=True, no_scrollbar=True, no_scroll_with_mouse=True):
            _build_table_vs_phai()
        dpg.add_spacer(width=4)
        with getattr(dpg, "child_window")(width=-1, height=225, border=True, no_scrollbar=True, no_scroll_with_mouse=True):
            _build_table_vs_trai()

    dpg.add_spacer(height=6)
    dpg.add_separator()

    # Error box (hidden by default)
    with dpg.group(tag="error_group", show=False):
        dpg.add_spacer(height=4)
        dpg.add_text("", tag="err_short",     color=_C_ERR,   wrap=WIN_W - 30, indent=8)
        dpg.add_spacer(height=4)
        dpg.add_text("", tag="err_traceback", color=_C_TRACE, wrap=WIN_W - 30, indent=8)


```

- [ ] **Step 2: Syntax-check**

```bash
python -m py_compile scripts/test_an_que.py && echo "OK"
```
Expected: `OK`

- [ ] **Step 3: Commit**

```bash
git add scripts/test_an_que.py
git commit -m "feat(unified-app): extract _build_an_que_tab() wrapper for tab layout"
```

---

## Task 7: Add `_build_predict_tab()` — Tab 2 UI

**Files:**
- Modify: `scripts/test_an_que.py` (add new function after `_build_an_que_tab`)

### Context

This builds the entire Tab 2 layout:
- Source radio button (Từ An Quẻ / Upload ảnh)
- Summary panel (`grp_predict_summary`, shown for "Từ An Quẻ")
- File picker panel (`grp_predict_file`, shown for "Upload ảnh")
- Mode combo + Run button + status label
- Scrollable RAG output area (step groups, synthesis, verdict) — all `pd_*` tags
- File dialog widget (tag `"file_dialog_predict"`)

It also populates `_all_steps` from `KnowledgeLoader`.

- [ ] **Step 1: Add `_build_predict_tab()` between `_build_an_que_tab()` and `_build_ui()`**

```python
def _build_predict_tab() -> None:
    """Build Tab 2 — ★ Dự Đoán: RAG prediction panel."""
    global _all_steps

    # Populate _all_steps once at startup
    try:
        loader = KnowledgeLoader(BETTING_KNOWLEDGE_DIR)
        _all_steps = loader.load_steps()
    except Exception:
        _all_steps = []

    dpg.add_spacer(height=6)

    # ── Source selector ───────────────────────────────────────────
    with dpg.group(horizontal=True):
        dpg.add_text("Nguồn quẻ:", color=_C_SUB)
        dpg.add_spacer(width=8)
        dpg.add_radio_button(
            items=["Từ An Quẻ", "Upload ảnh"],
            tag="predict_source_radio",
            horizontal=True,
            default_value="Từ An Quẻ",
            callback=lambda s, a, u: _apply_predict_source(a),
        )

    dpg.add_spacer(height=8)

    # ── Summary panel (Từ An Quẻ mode) ───────────────────────────
    with dpg.group(tag="grp_predict_summary", show=True):
        dpg.add_text("⚠ Chưa có quẻ — hãy chạy An Quẻ trước",
                     tag="lbl_predict_badge", color=(255, 215, 0))
        dpg.add_text("", tag="lbl_predict_summary_nhat",   color=_C_NHAT)
        dpg.add_text("", tag="lbl_predict_summary_the_ung", color=_C_THE)
        dpg.add_text("", tag="lbl_predict_summary_dong",   color=_C_DONG)
        dpg.add_spacer(height=6)

    # ── File picker panel (Upload ảnh mode) ───────────────────────
    with dpg.group(tag="grp_predict_file", show=False):
        with dpg.group(horizontal=True):
            dpg.add_button(
                label="Chọn ảnh",
                callback=lambda: dpg.show_item("file_dialog_predict"),
                width=100,
            )
            dpg.add_spacer(width=8)
            dpg.add_text("Chưa chọn file", tag="predict_file_label", color=_C_SUB)
        dpg.add_spacer(height=6)

    # ── Controls ──────────────────────────────────────────────────
    with dpg.group(horizontal=True):
        dpg.add_text("Loại cược:", color=_C_SUB)
        dpg.add_spacer(width=8)
        dpg.add_combo(
            tag="predict_mode_combo",
            items=list(_BETTING_MODES.keys()),
            default_value="Tất cả",
            width=200,
        )
        dpg.add_spacer(width=12)
        dpg.add_button(
            label="▶ Dự đoán",
            tag="predict_run_btn",
            callback=_on_predict_run_clicked,
            enabled=False,
            width=120,
        )

    dpg.add_spacer(height=4)
    dpg.add_text("Trạng thái: Đang chờ...", tag="predict_status", color=_C_SUB)
    dpg.add_separator()
    dpg.add_spacer(height=4)

    # ── Scrollable RAG output area ────────────────────────────────
    with getattr(dpg, "child_window")(autosize_x=True, height=600, border=False):
        for step in _all_steps:
            with dpg.group(tag=f"pd_step_group_{step.step_id}", show=False):
                dpg.add_text(
                    f"▌ Bước {step.step_id} — {step.topic}",
                    color=(255, 215, 0),
                )
                dpg.add_text("", tag=f"pd_step_text_{step.step_id}", wrap=WIN_W - 40)
                dpg.add_spacer(height=10)

        dpg.add_separator(tag="pd_synthesis_sep", show=False)
        dpg.add_spacer(height=4)
        dpg.add_text("══ TỔNG HỢP ══", tag="pd_synthesis_label",
                     show=False, color=(100, 220, 255))
        dpg.add_text("", tag="pd_synthesis_text", wrap=WIN_W - 40, show=False)

        dpg.add_spacer(height=12)
        dpg.add_separator(tag="pd_verdict_sep", show=False)
        dpg.add_spacer(height=8)
        dpg.add_text("══ KẾT LUẬN ══", tag="pd_verdict_label",
                     show=False, color=(255, 255, 255))
        dpg.add_spacer(height=6)
        dpg.add_text("", tag="pd_verdict_text", show=False)
        dpg.add_text("", tag="pd_verdict_sub",  show=False)
        dpg.add_spacer(height=12)

    # ── File dialog ───────────────────────────────────────────────
    with dpg.file_dialog(
        tag="file_dialog_predict",
        directory_selector=False,
        show=False,
        callback=_on_predict_file_selected,
        width=700,
        height=400,
    ):
        dpg.add_file_extension(".png",  color=(0, 255, 0, 255))
        dpg.add_file_extension(".jpg",  color=(0, 255, 0, 255))
        dpg.add_file_extension(".jpeg", color=(0, 255, 0, 255))
```

- [ ] **Step 2: Syntax-check**

```bash
python -m py_compile scripts/test_an_que.py && echo "OK"
```
Expected: `OK`

- [ ] **Step 3: Commit**

```bash
git add scripts/test_an_que.py
git commit -m "feat(unified-app): add _build_predict_tab() with source radio, summary, file picker, RAG output"
```

---

## Task 8: Rewrite `_build_ui()` to Use Tab Bar, Update `main()`

**Files:**
- Modify: `scripts/test_an_que.py` (`_build_ui` and `main` functions)

### Context

`_build_ui()` currently builds everything inline inside a single window. We rewrite it to use `dpg.tab_bar` containing two tabs that call the new wrapper functions. We also update `main()` to bind the 36px large font to `"pd_verdict_text"` after the UI is built.

- [ ] **Step 1: Replace `_build_ui()` entirely**

Find the entire `_build_ui()` function (from `def _build_ui() -> None:` through the last line `dpg.add_text("", tag="err_traceback", ...)`).

Replace with:

```python
def _build_ui() -> None:
    with dpg.window(
        label="I Ching — An Quẻ & Dự Đoán",
        tag="main_window",
        width=WIN_W,
        height=WIN_H,
        no_close=True,
    ):
        with dpg.tab_bar(tag="main_tabs"):
            with dpg.tab(label="⚊ An Quẻ", tag="tab_an_que"):
                _build_an_que_tab()
            with dpg.tab(label="★ Dự Đoán", tag="tab_du_doan"):
                _build_predict_tab()
```

- [ ] **Step 2: Update `main()` to bind large font after UI build**

Find the `main()` function:
```python
def main() -> None:
    dpg.create_context()
    _init_textures()
    _load_font()

    dpg.create_viewport(
        title="Test An Quẻ — Lục Hào Nạp Giáp",
        width=WIN_W + 20,
        height=WIN_H + 40,
        resizable=True,
    )
    dpg.setup_dearpygui()
    _build_ui()

    dpg.set_primary_window("main_window", True)
    dpg.show_viewport()
    dpg.start_dearpygui()
    dpg.destroy_context()
```

Replace with:
```python
def main() -> None:
    dpg.create_context()
    _init_textures()
    _load_font()

    dpg.create_viewport(
        title="I Ching — An Quẻ & Dự Đoán",
        width=WIN_W + 20,
        height=WIN_H + 40,
        resizable=True,
    )
    dpg.setup_dearpygui()
    _build_ui()

    # Bind 36px font to verdict text (must be done after _build_ui creates the tag)
    if _large_font is not None:
        dpg.bind_item_font("pd_verdict_text", _large_font)

    dpg.set_primary_window("main_window", True)
    dpg.show_viewport()
    dpg.start_dearpygui()
    dpg.destroy_context()
```

- [ ] **Step 3: Syntax-check**

```bash
python -m py_compile scripts/test_an_que.py && echo "OK"
```
Expected: `OK`

- [ ] **Step 4: Commit**

```bash
git add scripts/test_an_que.py
git commit -m "feat(unified-app): rewrite _build_ui() with tab_bar, update main() with large font bind"
```

---

## Task 9: Delete `src/iching/gui.py`

**Files:**
- Delete: `src/iching/gui.py`

### Context

`gui.py` is now fully superseded by the merged `test_an_que.py`. Before deleting, verify nothing else imports it.

- [ ] **Step 1: Verify no other file imports `gui.py`**

```bash
grep -r "from src.iching.gui" src/ scripts/ && echo "FOUND — do not delete" || echo "Safe to delete"
grep -r "from src.iching import.*gui" src/ scripts/ && echo "FOUND — do not delete" || echo "Safe to delete"
```
Expected: both output `Safe to delete`

- [ ] **Step 2: Check `src/iching/__init__.py` for gui reference**

```bash
grep "gui" src/iching/__init__.py && echo "FOUND" || echo "Not referenced"
```
Expected: `Not referenced`

> If any reference is found, remove it before deleting the file.

- [ ] **Step 3: Delete the file**

```bash
git rm src/iching/gui.py
```

- [ ] **Step 4: Commit deletion**

```bash
git commit -m "feat(unified-app): delete src/iching/gui.py — fully merged into test_an_que.py"
```

---

## Task 10: Smoke Test — Verify Both Tabs Work

**Files:**
- No code changes

### Context

A full integration test: launch the app, verify both tabs render without errors, and confirm the transfer flow.

- [ ] **Step 1: Launch the app**

```bash
python scripts/test_an_que.py
```
Expected: Window opens with title "I Ching — An Quẻ & Dự Đoán". Two tabs visible: "⚊ An Quẻ" and "★ Dự Đoán".

- [ ] **Step 2: Verify Tab 1 — An Quẻ**

1. Click "⚊ An Quẻ" tab (should be active by default).
2. Set some Hào values. Click "An Quẻ".
3. Verify: hexagram images appear, tables fill in, "★ Thế" / "★ Ứng" labels display correctly.
4. Verify: "▶ Gửi sang Dự đoán" button appears after successful submit.

- [ ] **Step 3: Verify transfer button flow**

1. Click "▶ Gửi sang Dự đoán".
2. Expected: App switches to "★ Dự Đoán" tab. Source radio shows "Từ An Quẻ". Summary panel shows "✓ Đã nhận quẻ từ An Quẻ" in green with Nhật Thần / Nguyệt Lệnh / Hào động info. "▶ Dự đoán" button is now enabled.

- [ ] **Step 4: Verify Tab 2 — Upload ảnh mode**

1. Click "★ Dự Đoán" tab.
2. Switch source radio to "Upload ảnh".
3. Expected: Summary panel hides, file picker appears. "▶ Dự đoán" disabled until file selected.

- [ ] **Step 5: Verify Tab 2 — Mode combo**

1. Click mode combo. Expected: shows "Tất cả", "Đánh bạc (Casino)", "Đua ngựa", "Xổ số / Vé số".

- [ ] **Step 6: Done — no commit needed for smoke test**

```
✓ Both tabs render
✓ Transfer button sends structured data to Tab 2
✓ Source selector correctly shows/hides panels
✓ Mode combo populated correctly
```

---

## Summary

| Task | Description | Commit |
|---|---|---|
| 1 | Imports + window constants + module-level state | `feat(unified-app): add imports, widen window, add shared state vars` |
| 2 | Port `_BETTING_MODES` + `_StreamingRAGChain` | `feat(unified-app): port _BETTING_MODES and _StreamingRAGChain from gui.py` |
| 3 | Update `_load_font()` for 36px | `feat(unified-app): load 36px large font for verdict display` |
| 4 | Add all pipeline callbacks + helpers | `feat(unified-app): add Tab 2 pipeline callbacks, async functions, and helpers` |
| 5 | Modify `_on_submit()` + add transfer button | `feat(unified-app): store last result and show transfer button after an_que` |
| 6 | Add `_build_an_que_tab()` wrapper | `feat(unified-app): extract _build_an_que_tab() wrapper for tab layout` |
| 7 | Add `_build_predict_tab()` | `feat(unified-app): add _build_predict_tab() with all Tab 2 UI` |
| 8 | Rewrite `_build_ui()` + update `main()` | `feat(unified-app): rewrite _build_ui() with tab_bar, update main()` |
| 9 | Delete `src/iching/gui.py` | `feat(unified-app): delete src/iching/gui.py` |
| 10 | Smoke test | — |
