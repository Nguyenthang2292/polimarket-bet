# I Ching Unified App Implementation Plan

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Hợp nhất `scripts/test_an_que.py` và `src/iching/gui.py` thành một DearPyGUI app 2 tab, cho phép chuyển trực tiếp `IChingResult` từ tab An Quẻ sang tab Dự Đoán mà không cần OCR, đồng thời vẫn giữ nguyên luồng upload ảnh hiện có.

**Architecture:** Giữ `scripts/test_an_que.py` làm entrypoint GUI duy nhất và port phần prediction/RAG từ `src/iching/gui.py` sang cùng file dưới dạng các helper tách biệt cho Tab 2. Không đụng vào `src/iching/core/` hay `src/iching/rag/`; toàn bộ thay đổi nằm ở lớp orchestration/UI, kèm một test file mới để khóa hành vi stateful của GUI callbacks trước khi xóa file GUI cũ.

**Tech Stack:** Python 3.12, DearPyGUI 2.x, `python-dotenv`, Gemini OCR/RAG helpers hiện có, `pytest`, `unittest.mock`, `importlib.util`

---

## Implementation Rules

- Use `@test-driven-development` for every behavior change in callbacks and pipeline entrypoints.
- Use `@verification-before-completion` before claiming the migration is done.
- Keep blast radius small: only `scripts/test_an_que.py`, one new test file under `tests/iching/`, and deletion of `src/iching/gui.py`.
- Prefer `uv run pytest ... -v` from repo root for all test commands.
- Commit after each task with a narrow diff.

### Task 1: Create the GUI migration test harness

**Files:**
- Create: `tests/iching/test_unified_app_gui.py`
- Modify: `scripts/test_an_que.py:1-40` (only if importability tweaks are needed for tests)

**Step 1: Write the failing test file skeleton**

```python
from __future__ import annotations

import importlib.util
from pathlib import Path


def load_script_module():
    script_path = Path("scripts/test_an_que.py")
    spec = importlib.util.spec_from_file_location("unified_iching_app", script_path)
    module = importlib.util.module_from_spec(spec)
    assert spec is not None and spec.loader is not None
    spec.loader.exec_module(module)
    return module
```

**Step 2: Add a tiny fake DPG object for callback tests**

```python
class FakeDPG:
    def __init__(self) -> None:
        self.values: dict[str, object] = {}
        self.configured: dict[str, dict[str, object]] = {}
        self.shown: list[str] = []
        self.hidden: list[str] = []

    def set_value(self, tag: str, value: object) -> None:
        self.values[tag] = value

    def get_value(self, tag: str) -> object:
        return self.values[tag]

    def configure_item(self, tag: str, **kwargs: object) -> None:
        self.configured.setdefault(tag, {}).update(kwargs)

    def show_item(self, tag: str) -> None:
        self.shown.append(tag)

    def hide_item(self, tag: str) -> None:
        self.hidden.append(tag)
```

**Step 3: Add the first failing tests for transfer/source switching**

```python
def test_on_send_to_predict_moves_last_result_into_shared_result(monkeypatch):
    module = load_script_module()
    fake_dpg = FakeDPG()
    monkeypatch.setattr(module, "dpg", fake_dpg)
    fake_result = object()
    module._last_result = fake_result

    called = {"refresh": False, "apply": None}
    monkeypatch.setattr(module, "_refresh_predict_summary", lambda: called.__setitem__("refresh", True))
    monkeypatch.setattr(module, "_apply_predict_source", lambda source: called.__setitem__("apply", source))

    module._on_send_to_predict()

    assert module._shared_result is fake_result
    assert fake_dpg.values["predict_source_radio"] == "Từ An Quẻ"
    assert fake_dpg.values["main_tabs"] == "tab_du_doan"
    assert called == {"refresh": True, "apply": "Từ An Quẻ"}
```

**Step 4: Add failing tests for summary rendering and button enablement**

```python
def test_refresh_predict_summary_without_shared_result_shows_warning(monkeypatch):
    module = load_script_module()
    fake_dpg = FakeDPG()
    monkeypatch.setattr(module, "dpg", fake_dpg)
    module._shared_result = None

    module._refresh_predict_summary()

    assert "Chưa có quẻ" in fake_dpg.values["lbl_predict_badge"]
    assert fake_dpg.values["lbl_predict_summary_nhat"] == ""


def test_apply_predict_source_enables_run_button_only_when_shared_result_exists(monkeypatch):
    module = load_script_module()
    fake_dpg = FakeDPG()
    monkeypatch.setattr(module, "dpg", fake_dpg)
    module._shared_result = None

    module._apply_predict_source("Từ An Quẻ")

    assert fake_dpg.configured["predict_run_btn"]["enabled"] is False
    assert "grp_predict_summary" in fake_dpg.shown
    assert "grp_predict_file" in fake_dpg.hidden
```

**Step 5: Run the targeted tests and confirm they fail**

Run: `uv run pytest tests/iching/test_unified_app_gui.py -v`

Expected: FAIL with missing attributes like `_on_send_to_predict`, `_refresh_predict_summary`, or wrong UI state.

**Step 6: Commit the red test scaffold**

```bash
git add tests/iching/test_unified_app_gui.py
git commit -m "test: add unified iching gui migration harness"
```

### Task 2: Merge imports, constants, module state, and font loading

**Files:**
- Modify: `scripts/test_an_que.py:1-120`
- Reference: `src/iching/gui.py:1-171`
- Test: `tests/iching/test_unified_app_gui.py`

**Step 1: Extend the imports in `scripts/test_an_que.py`**

```python
import asyncio
import os
import threading

from dotenv import find_dotenv, load_dotenv
from src.iching._config import KNOWLEDGE_DIR
from src.iching.core.data_models import IChingResult
from src.iching.core.result_extractor import IChingResultExtractor
from src.iching.rag.chain import ChainResult, RAGChain, StepResult
from src.iching.rag.knowledge_loader import KnowledgeLoader, ReasoningStep
```

**Step 2: Add the dotenv/bootstrap constants directly after `_ROOT`**

```python
BETTING_KNOWLEDGE_DIR = KNOWLEDGE_DIR / "predict" / "betting"
load_dotenv(find_dotenv(usecwd=True))
```

**Step 3: Port `_BETTING_MODES`, `_StreamingRAGChain`, and module state**

```python
_large_font: int | None = None
_last_result: IChingResult | None = None
_shared_result: IChingResult | None = None
_predict_image_path: str = ""
_all_steps: list[ReasoningStep] = []
```

**Step 4: Replace `_load_font()` with the merged 16px + 36px loader**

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
                    _large_font = large_font
                    return
                except Exception:
                    continue
```

**Step 5: Update window constants to the spec values**

```python
WIN_W = 1200
WIN_H = 1060
```

**Step 6: Run the focused test file**

Run: `uv run pytest tests/iching/test_unified_app_gui.py -v`

Expected: Still FAIL, but now on missing Tab 2 callbacks rather than import/state errors.

**Step 7: Commit**

```bash
git add scripts/test_an_que.py tests/iching/test_unified_app_gui.py
git commit -m "feat: port shared iching prediction state into an que app"
```

### Task 3: Add Tab 1 transfer behavior and keep existing An Quẻ flow intact

**Files:**
- Modify: `scripts/test_an_que.py:341-430`
- Test: `tests/iching/test_unified_app_gui.py`

**Step 1: Extend the test file with a failing assertion for `_on_submit()`**

```python
def test_on_submit_stores_last_result_and_reveals_transfer_button(monkeypatch):
    module = load_script_module()
    fake_dpg = FakeDPG()
    monkeypatch.setattr(module, "dpg", fake_dpg)
    monkeypatch.setattr(module, "_read_input", lambda: ([1, 1, 1, 1, 1, 1], [False] * 6))
    monkeypatch.setattr(module, "_clear_output", lambda: None)
    monkeypatch.setattr(module, "_render_result", lambda result: None)
    monkeypatch.setattr(module, "_lines_to_grouped", lambda lines, moving: ["NNS"] * 6)
    monkeypatch.setattr(module, "_lines_to_grouped_trai", lambda lines, moving: ["NSS"] * 6)
    monkeypatch.setattr(module, "_update_texture", lambda *args, **kwargs: None)

    fake_result = object()
```

**Step 2: Patch `_on_submit()` to persist `_last_result` and reveal the button**

```python
def _on_submit() -> None:
    global _last_result
    ...
    try:
        result = an_que(lines, moving)
        _last_result = result
        _render_result(result)
        dpg.show_item("btn_send_to_predict")
    except Exception as exc:
        _render_error(exc)
```

**Step 3: Add the new transfer button inside `_build_input_panel()`**

```python
dpg.add_button(
    label="▶ Gửi sang Dự đoán",
    tag="btn_send_to_predict",
    callback=_on_send_to_predict,
    width=180,
    height=34,
    show=False,
)
```

**Step 4: Implement `_on_send_to_predict()` exactly once near the other callbacks**

```python
def _on_send_to_predict() -> None:
    global _shared_result
    _shared_result = _last_result
    _refresh_predict_summary()
    dpg.set_value("predict_source_radio", "Từ An Quẻ")
    _apply_predict_source("Từ An Quẻ")
    dpg.set_value("main_tabs", "tab_du_doan")
```

**Step 5: Run the target tests**

Run: `uv run pytest tests/iching/test_unified_app_gui.py -v`

Expected: PASS for transfer tests, FAIL on missing Tab 2 UI helpers.

**Step 6: Commit**

```bash
git add scripts/test_an_que.py tests/iching/test_unified_app_gui.py
git commit -m "feat: add an que to prediction handoff"
```

### Task 4: Refactor the top-level UI into two tabs

**Files:**
- Modify: `scripts/test_an_que.py:505-620`
- Test: `tests/iching/test_unified_app_gui.py`

**Step 1: Extract the current An Quẻ body into `_build_an_que_tab()` without behavior changes**

```python
def _build_an_que_tab() -> None:
    with dpg.group(horizontal=True):
        with dpg.child_window(width=400, height=250, border=False, no_scrollbar=True, no_scroll_with_mouse=True):
            _build_input_panel()
        with dpg.child_window(width=-1, height=250, border=False, no_scrollbar=True, no_scroll_with_mouse=True):
            _build_image_panel()
    ...
```

**Step 2: Add a failing smoke test for the new main tab structure**

```python
def test_build_ui_uses_main_tabs(monkeypatch):
    module = load_script_module()
    calls = []
```

**Step 3: Rewrite `_build_ui()` to use one `main_window` and a `dpg.tab_bar(tag="main_tabs")`**

```python
def _build_ui() -> None:
    with dpg.window(tag="main_window", label="I Ching", no_close=True, width=WIN_W, height=WIN_H):
        with dpg.tab_bar(tag="main_tabs"):
            with dpg.tab(label="⚊ An Quẻ", tag="tab_an_que"):
                _build_an_que_tab()
            with dpg.tab(label="★ Dự Đoán", tag="tab_du_doan"):
                _build_predict_tab()
```

**Step 4: Bind the large font immediately after `_build_ui()`**

```python
_build_ui()
if _large_font is not None:
    dpg.bind_item_font("pd_verdict_text", _large_font)
```

**Step 5: Run the targeted tests**

Run: `uv run pytest tests/iching/test_unified_app_gui.py -v`

Expected: PASS for main tab smoke tests; FAIL on `_build_predict_tab()` or missing `pd_*` tags.

**Step 6: Commit**

```bash
git add scripts/test_an_que.py tests/iching/test_unified_app_gui.py
git commit -m "refactor: split unified iching ui into tabs"
```

### Task 5: Build Tab 2 source selector, summary panel, file picker, and output placeholders

**Files:**
- Modify: `scripts/test_an_que.py:430-620`
- Test: `tests/iching/test_unified_app_gui.py`

**Step 1: Add the failing tests for summary text formatting and file selection**

```python
def test_refresh_predict_summary_formats_shared_result(monkeypatch):
    module = load_script_module()
    fake_dpg = FakeDPG()
    monkeypatch.setattr(module, "dpg", fake_dpg)
    module._shared_result = make_fake_result_with_moving_lines([2, 5])

    module._refresh_predict_summary()

    assert fake_dpg.values["lbl_predict_badge"] == "✓ Đã nhận quẻ từ An Quẻ"
    assert fake_dpg.values["lbl_predict_summary_dong"] == "Hào động: 2, 5"


def test_on_predict_file_selected_updates_label_and_enables_run(monkeypatch):
    module = load_script_module()
    fake_dpg = FakeDPG()
    monkeypatch.setattr(module, "dpg", fake_dpg)

    module._on_predict_file_selected(None, {"file_path_name": "C:/tmp/hexagram.png"})

    assert module._predict_image_path == "C:/tmp/hexagram.png"
    assert fake_dpg.values["predict_file_label"] == "hexagram.png"
    assert fake_dpg.configured["predict_run_btn"]["enabled"] is True
```

**Step 2: Implement `_refresh_predict_summary()` exactly per spec**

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
        dpg.set_value("lbl_predict_summary_nhat", f"Nhật Thần: {r.nhat_than}   Nguyệt Lệnh: {r.nguyet_lenh}")
        dpg.set_value("lbl_predict_summary_the_ung", f"Thế: Hào {r.the_vi_tri}   Ứng: Hào {r.ung_vi_tri}")
        dong_nums = [str(h.hao) for h in r.que_phai if h.is_dong]
        dpg.set_value("lbl_predict_summary_dong", f"Hào động: {', '.join(dong_nums) or 'không có'}")
```

**Step 3: Implement `_apply_predict_source()` and `_on_predict_file_selected()`**

```python
def _apply_predict_source(source: str) -> None:
    if source == "Từ An Quẻ":
        dpg.show_item("grp_predict_summary")
        dpg.hide_item("grp_predict_file")
        dpg.configure_item("predict_run_btn", enabled=_shared_result is not None)
    else:
        dpg.hide_item("grp_predict_summary")
        dpg.show_item("grp_predict_file")
        dpg.configure_item("predict_run_btn", enabled=bool(_predict_image_path))
```

**Step 4: Build `_build_predict_tab()` with the radio, summary group, file dialog, combo, button, status, and `pd_*` placeholders**

```python
def _build_predict_tab() -> None:
    global _all_steps
    try:
        loader = KnowledgeLoader(BETTING_KNOWLEDGE_DIR)
        _all_steps = loader.load_steps()
    except Exception:
        _all_steps = []

    dpg.add_radio_button(
        items=["Từ An Quẻ", "Upload ảnh"],
        tag="predict_source_radio",
        horizontal=True,
        default_value="Từ An Quẻ",
        callback=lambda s, a, u: _apply_predict_source(a),
    )
    ...
```

**Step 5: Use `file_dialog_predict` instead of `file_dialog`**

```python
with dpg.file_dialog(
    tag="file_dialog_predict",
    directory_selector=False,
    show=False,
    callback=_on_predict_file_selected,
    width=700,
    height=400,
):
```

**Step 6: Run the target tests**

Run: `uv run pytest tests/iching/test_unified_app_gui.py -v`

Expected: PASS for summary/source/file-selection tests; FAIL only on pipeline entrypoints or reset/verdict helpers.

**Step 7: Commit**

```bash
git add scripts/test_an_que.py tests/iching/test_unified_app_gui.py
git commit -m "feat: add prediction tab controls to unified iching app"
```

### Task 6: Implement output reset, verdict rendering, and the dual-source run button flow

**Files:**
- Modify: `scripts/test_an_que.py:430-620`
- Test: `tests/iching/test_unified_app_gui.py`

**Step 1: Add failing tests for `_reset_predict_output()` and `_on_predict_run_clicked()`**

```python
def test_reset_predict_output_hides_all_prediction_sections(monkeypatch):
    module = load_script_module()
    fake_dpg = FakeDPG()
    monkeypatch.setattr(module, "dpg", fake_dpg)
    module._all_steps = [SimpleNamespace(step_id="tong-quan")]

    module._reset_predict_output()

    assert fake_dpg.configured["pd_step_group_tong-quan"]["show"] is False
    assert fake_dpg.values["pd_verdict_text"] == ""


def test_on_predict_run_clicked_rejects_missing_shared_result(monkeypatch):
    module = load_script_module()
    fake_dpg = FakeDPG()
    fake_dpg.values["predict_source_radio"] = "Từ An Quẻ"
    fake_dpg.values["predict_mode_combo"] = "Tất cả"
    monkeypatch.setattr(module, "dpg", fake_dpg)
    monkeypatch.setattr(module, "_reset_predict_output", lambda: None)
    module._shared_result = None

    module._on_predict_run_clicked()

    assert fake_dpg.values["predict_status"] == "Lỗi: Chưa có quẻ từ An Quẻ."
```

**Step 2: Implement `_reset_predict_output()`**

```python
def _reset_predict_output() -> None:
    for step in _all_steps:
        dpg.configure_item(f"pd_step_group_{step.step_id}", show=False)
        dpg.set_value(f"pd_step_text_{step.step_id}", "")
    for tag in (
        "pd_synthesis_sep",
        "pd_synthesis_label",
        "pd_synthesis_text",
        "pd_verdict_sep",
        "pd_verdict_label",
        "pd_verdict_text",
        "pd_verdict_sub",
    ):
        dpg.configure_item(tag, show=False)
    dpg.set_value("pd_synthesis_text", "")
    dpg.set_value("pd_verdict_text", "")
    dpg.set_value("pd_verdict_sub", "")
```

**Step 3: Implement `_show_predict_verdict()`**

```python
def _show_predict_verdict(verdict: str) -> None:
    if verdict == "YES":
        color, label = (60, 220, 100), "NÊN ĐẶT CƯỢC"
    elif verdict == "NO":
        color, label = (255, 80, 80), "KHÔNG NÊN ĐẶT CƯỢC"
    else:
        color, label = (255, 215, 0), "KHÔNG XÁC ĐỊNH"
    dpg.configure_item("pd_verdict_sep", show=True)
    dpg.configure_item("pd_verdict_label", show=True)
    dpg.configure_item("pd_verdict_text", default_value=verdict, color=color, show=True)
    dpg.configure_item("pd_verdict_sub", default_value=label, color=color, show=True)
```

**Step 4: Implement `_on_predict_run_clicked()` with the thread split**

```python
def _on_predict_run_clicked() -> None:
    source = dpg.get_value("predict_source_radio")
    mode = dpg.get_value("predict_mode_combo")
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
        ...
```

**Step 5: Run the target tests**

Run: `uv run pytest tests/iching/test_unified_app_gui.py -v`

Expected: PASS for callback behavior; FAIL on missing async pipeline functions only.

**Step 6: Commit**

```bash
git add scripts/test_an_que.py tests/iching/test_unified_app_gui.py
git commit -m "feat: add prediction output and run controls"
```

### Task 7: Port the async RAG pipeline for direct-result and OCR flows

**Files:**
- Modify: `scripts/test_an_que.py:430-620`
- Test: `tests/iching/test_unified_app_gui.py`
- Reference: `src/iching/gui.py:196-281`

**Step 1: Add failing async tests for the direct pipeline**

```python
@pytest.mark.anyio
async def test_run_pipeline_direct_updates_status_and_verdict(monkeypatch):
    module = load_script_module()
    fake_dpg = FakeDPG()
    monkeypatch.setattr(module, "dpg", fake_dpg)
    module._all_steps = [SimpleNamespace(step_id="tong-quan", topic="Tổng quan")]
```

**Step 2: Implement `_run_pipeline_direct()`**

```python
async def _run_pipeline_direct(iching_result: IChingResult, mode: str) -> None:
    api_key = os.environ.get("GEMINI_TEXT_API_KEY", "")
    allowed_ids = _BETTING_MODES.get(mode)
    active_steps = _all_steps if allowed_ids is None else [s for s in _all_steps if s.step_id in allowed_ids]
    total = len(active_steps)
    dpg.set_value("predict_status", f"Chạy RAG [{mode}] — {total} bước...")

    def on_step_done(idx, step):
        dpg.configure_item(f"pd_step_group_{step.step_id}", show=True)
        dpg.set_value(f"pd_step_text_{step.step_id}", step.reasoning)
        dpg.set_value("predict_status", f"Trạng thái: [{mode}] Bước {idx+1}/{total} — {step.topic}")

    def on_chain_done(chain_result):
        dpg.configure_item("pd_synthesis_sep", show=True)
        dpg.configure_item("pd_synthesis_label", show=True)
        dpg.configure_item("pd_synthesis_text", default_value=chain_result.final_interpretation, show=True)
        dpg.set_value("predict_status", "Trạng thái: Đang rút ra kết luận YES/NO...")
```

**Step 3: Preserve the network-timeout error mapping from the spec**

```python
    except Exception as exc:
        err_str = str(exc)
        msg = (
            "Lỗi mạng: Không kết nối được Gemini API."
            if ("10060" in err_str or "timed out" in err_str.lower() or "WinError" in err_str)
            else f"Lỗi RAG: {exc}"
        )
        dpg.set_value("predict_status", msg)
        dpg.configure_item("predict_run_btn", enabled=True)
        return
```

**Step 4: Implement `_run_pipeline_from_image()` as OCR wrapper only**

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

**Step 5: Run the full targeted test file**

Run: `uv run pytest tests/iching/test_unified_app_gui.py -v`

Expected: PASS for the new GUI migration tests.

**Step 6: Smoke-check the script syntax**

Run: `uv run python -m py_compile scripts/test_an_que.py`

Expected: no output

**Step 7: Commit**

```bash
git add scripts/test_an_que.py tests/iching/test_unified_app_gui.py
git commit -m "feat: port iching prediction pipeline into unified gui"
```

### Task 8: Delete the obsolete GUI module and verify there are no remaining references

**Files:**
- Delete: `src/iching/gui.py`
- Modify: `src/iching/README.md` (only if it still documents the deleted GUI path)
- Verify: `src/`, `tests/`, `scripts/`

**Step 1: Run the pre-deletion reference scan**

Run: `rg -n "src\\.iching\\.gui|from src\\.iching import gui|from src\\.iching\\.gui" src tests scripts`

Expected: no matches

**Step 2: Delete the obsolete file**

```bash
git rm src/iching/gui.py
```

**Step 3: Update any stale documentation only if the scan or README still mentions the deleted GUI**

```markdown
- Remove references that tell users to run `src/iching/gui.py`
- Point users to `python scripts/test_an_que.py`
```

**Step 4: Re-run the reference scan**

Run: `rg -n "src\\.iching\\.gui|from src\\.iching import gui|from src\\.iching\\.gui" src tests scripts`

Expected: no matches

**Step 5: Commit**

```bash
git add src/iching/README.md
git commit -m "refactor: remove legacy iching prediction gui"
```

### Task 9: End-to-end verification of the unified GUI migration

**Files:**
- Verify: `scripts/test_an_que.py`
- Verify: `tests/iching/test_unified_app_gui.py`
- Verify: `tests/iching/`

**Step 1: Run the focused GUI migration tests**

Run: `uv run pytest tests/iching/test_unified_app_gui.py -v`

Expected: all PASS

**Step 2: Run the existing I Ching regression suite**

Run: `uv run pytest tests/iching/ -v --tb=short`

Expected: existing I Ching tests still PASS; no regression in `core`, `rag`, or CLI behavior.

**Step 3: Run a syntax sanity check on the final script**

Run: `uv run python -m py_compile scripts/test_an_que.py`

Expected: no output

**Step 4: Manual smoke test**

Run: `uv run python scripts/test_an_que.py`

Expected:
- Tab `⚊ An Quẻ` opens first
- `▶ Gửi sang Dự đoán` is hidden until a valid `an_que()` run
- Clicking the transfer button switches to Tab `★ Dự Đoán`
- Source `Từ An Quẻ` enables `▶ Dự đoán` only when `_shared_result` exists
- Source `Upload ảnh` enables `▶ Dự đoán` only after file selection
- Verdict uses 36px font on `pd_verdict_text`

**Step 5: Final commit**

```bash
git add scripts/test_an_que.py tests/iching/test_unified_app_gui.py src/iching/README.md
git commit -m "feat: unify an que and prediction gui"
```
