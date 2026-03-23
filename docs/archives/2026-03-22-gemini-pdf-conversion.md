# Plan: Gemini API PDF-to-Markdown Conversion

**Date:** 2026-03-22
**Status:** Ready for implementation

---

## Understanding Summary

- **What:** Nhánh conversion thứ 4 — PDF scan → pymupdf render từng trang → Gemini Vision API → ghép `.md`
- **Why:** Marker OCR quá chậm với PDF scan; Gemini Vision đã proven trong repair flow
- **Who:** User xử lý sách Lục Hào scan (< 50 trang)
- **Key constraints:** pymupdf (no poppler), sequential API calls, determinate progress bar
- **Non-goals:** PDF có text layer, concurrent requests, retry tự động

---

## Assumptions

1. DPI render: **150** — cân bằng chất lượng vs. payload size
2. Progress signature: `Callable[[int, int], None]` — `(page_processed, total_pages)`
3. `GEMINI_API_KEY` từ env (đồng nhất với repair flow hiện tại)
4. Page separator trong output: `"\n\n---\n\n"` (đồng nhất với Unstructured)
5. Lỗi 1 trang → ghi `<!-- Gemini error: page N -->`, tiếp tục (partial output > không có gì)
6. Button label: `"Chuyển sang MD (Gemini)"`

---

## Decision Log

| # | Quyết định | Alternatives | Lý do |
|---|---|---|---|
| 1 | Thêm `extract_full_page()` vào `GeminiVisionClient` | Client mới, inject prompt | Tái dùng model discovery + HTTP infra |
| 2 | `pymupdf` (fitz) | pdf2image+poppler | Không cần system dependency |
| 3 | DPI = 150 | 72, 200, 300 | Cân bằng chất lượng vs. payload size |
| 4 | Sequential API calls | 3-5 concurrent | PDF < 50 trang, đơn giản hơn, không cần rate-limit logic |
| 5 | Determinate progress (page/total) | Indeterminate | Biết total_pages sớm → UX tốt hơn |
| 6 | Lỗi 1 trang → comment, tiếp tục | Dừng hẳn | Partial output tốt hơn không có gì |
| 7 | Prompt chung cho mọi trang | Prompt riêng text/bảng | YAGNI, Gemini đủ thông minh tự phân biệt |

---

## File Changes

```
src/utils/
├── gemini_vision_client.py    ← SỬA: thêm _FULL_PAGE_PROMPT + extract_full_page()
├── pdf_tools_gemini.py        ← MỚI
small_pdf_helpers/
└── main.py                    ← SỬA: thêm button + handler + progress bridge
tests/utils/
├── test_gemini_vision_client.py   ← SỬA: thêm 1 test
└── test_pdf_tools_gemini.py       ← MỚI
pyproject.toml                 ← SỬA: thêm pymupdf dependency
```

---

## [x] Task 1 — Cài pymupdf

```toml
# pyproject.toml — dependencies
"pymupdf>=1.24.0",
```

Verify:
```bash
.venv/Scripts/python.exe -c "import fitz; print(fitz.__version__)"
```

---

## [x] Task 2 — Thêm `_FULL_PAGE_PROMPT` + `extract_full_page()` vào `GeminiVisionClient`

**File:** `src/utils/gemini_vision_client.py`

Thêm constant sau `_HEXAGRAM_PROMPT`:

```python
_FULL_PAGE_PROMPT = """Ảnh này là một trang sách tiếng Việt về Lục Hào (kinh dịch).
Hãy trích xuất TOÀN BỘ nội dung trang này thành Markdown:

- Tiêu đề, heading → dùng ## hoặc ###
- Đoạn văn thường → giữ nguyên
- Bảng quẻ hexagram → trích xuất đầy đủ theo format bảng Markdown
  (Hào | T/Ư | Lục Thân | Chi | Phục | TK | ...)
- Hexagram symbols: vạch dương = ━━━━━━, vạch âm = ━━  ━━
- Số thứ tự, ghi chú → giữ nguyên

Chỉ trả về Markdown thuần, không giải thích, không thêm nội dung ngoài trang."""
```

Thêm method vào class `GeminiVisionClient` (sau `extract_hexagram_table`):

```python
def extract_full_page(self, image: Image.Image) -> str:
    """Trích xuất toàn bộ nội dung một trang PDF thành Markdown.

    Dùng cho Gemini conversion flow.
    Khác với extract_hexagram_table() chỉ dùng cho repair flow.
    """
    model = self._resolve_model_name()
    response = self._client.models.generate_content(
        model=model,
        contents=[_FULL_PAGE_PROMPT, self._image_part(image)],
    )
    return self._parse_response(response)
```

Cập nhật `__all__` nếu cần.

---

## [x] Task 3 — Tạo `src/utils/pdf_tools_gemini.py`

```python
from __future__ import annotations

import os
from pathlib import Path
from typing import Callable

from src.utils.pdf_tools import resolve_markdown_output_path

ProgressCallback = Callable[[int, int], None]


def _emit_progress(
    progress_callback: ProgressCallback | None,
    processed: int,
    total: int,
) -> None:
    if progress_callback is None:
        return
    try:
        progress_callback(processed, total)
    except Exception:
        return


def _render_page(doc: object, page_index: int, dpi: int = 150) -> object:
    """Render một trang PDF thành PIL Image dùng pymupdf."""
    try:
        import fitz  # noqa: PLC0415
        from PIL import Image  # noqa: PLC0415
    except ImportError as error:
        raise RuntimeError(
            "Không thể tải pymupdf. Hãy cài đặt: pip install pymupdf"
        ) from error

    page = doc[page_index]  # type: ignore[index]
    mat = fitz.Matrix(dpi / 72, dpi / 72)
    pix = page.get_pixmap(matrix=mat)
    return Image.frombytes("RGB", [pix.width, pix.height], pix.samples)


def convert_pdf_to_markdown_gemini(
    input_pdf: str,
    output_dir: str,
    progress_callback: ProgressCallback | None = None,
) -> str:
    """Convert PDF to Markdown bằng cách gửi từng trang lên Gemini Vision API.

    Phù hợp với PDF scan (không có text layer).
    Progress callback: (page_processed, total_pages).
    Yêu cầu biến môi trường GEMINI_API_KEY.

    Raises:
        ValueError: Thiếu API key, file/dir không hợp lệ.
        RuntimeError: pymupdf chưa cài, hoặc tất cả trang đều lỗi.
    """
    api_key = os.environ.get("GEMINI_API_KEY", "")
    if not api_key:
        raise ValueError(
            "Thiếu GEMINI_API_KEY. Hãy thêm vào file .env hoặc biến môi trường."
        )

    input_path = Path(input_pdf).expanduser().resolve()
    output_directory = Path(output_dir).expanduser().resolve()

    if not input_path.is_file():
        raise ValueError("File PDF nguồn không tồn tại.")

    if not output_directory.is_dir():
        raise ValueError("Thư mục lưu không tồn tại.")

    if not os.access(output_directory, os.W_OK):
        raise ValueError("Thư mục lưu không có quyền ghi.")

    try:
        import fitz  # noqa: PLC0415
    except ImportError as error:
        raise RuntimeError(
            "Không thể tải pymupdf. Hãy cài đặt: pip install pymupdf"
        ) from error

    from src.utils.gemini_vision_client import GeminiVisionClient  # noqa: PLC0415

    client = GeminiVisionClient(api_key=api_key)
    output_path = resolve_markdown_output_path(str(output_directory), str(input_path))

    doc = fitz.open(str(input_path))
    total_pages = len(doc)

    _emit_progress(progress_callback, 0, total_pages)

    sections: list[str] = []
    error_count = 0

    for page_index in range(total_pages):
        try:
            image = _render_page(doc, page_index)
            text = client.extract_full_page(image)
            sections.append(text)
        except Exception as error:
            sections.append(f"<!-- Gemini error: page {page_index + 1} — {error} -->")
            error_count += 1

        _emit_progress(progress_callback, page_index + 1, total_pages)

    doc.close()

    if error_count == total_pages:
        raise RuntimeError(
            f"Gemini không trích xuất được nội dung từ tất cả {total_pages} trang."
        )

    markdown = "\n\n---\n\n".join(sections)
    output_path.write_text(markdown, encoding="utf-8")

    return str(output_path)


__all__ = ["convert_pdf_to_markdown_gemini"]
```

---

## [x] Task 4 — Cập nhật `main.py`

### 4a. Import
```python
from src.utils.pdf_tools_gemini import convert_pdf_to_markdown_gemini
```

### 4b. Thêm attribute trong `__init__`
```python
self.convert_gemini_button: ttk.Button | None = None
```

### 4c. Thêm button trong `_build_ui()`
```python
self.convert_gemini_button = ttk.Button(
    button_row,
    text="Chuyển sang MD (Gemini)",
    command=self.convert_pdf_gemini,
)
self.convert_gemini_button.grid(row=0, column=3, padx=(8, 0))
```

### 4d. Disable trong `_set_convert_busy()`
```python
if self.convert_gemini_button is not None:
    self.convert_gemini_button.configure(state=state)
```

### 4e. Progress handler mới
```python
def _on_gemini_progress(self, processed: int, total: int) -> None:
    if processed == 0:
        self._stop_progress()
        if self.progress_bar is not None:
            self.progress_bar.configure(mode="determinate")
        self.progress_value_var.set(0.0)
        self.progress_text_var.set(f"Đang xử lý trang 0/{total}...")
        return

    pct = (processed / total) * 100
    self.progress_value_var.set(pct)
    self.progress_text_var.set(f"Đang xử lý trang {processed}/{total}...")

    if processed == total:
        self.progress_text_var.set("Hoàn tất chuyển đổi (Gemini).")

def _dispatch_gemini_progress(self, processed: int, total: int) -> None:
    self.after(0, lambda: self._on_gemini_progress(processed, total))
```

### 4f. Handler button
```python
def convert_pdf_gemini(self) -> None:
    validated = self._validate_inputs()
    if validated is None:
        return

    input_pdf, output_dir = validated
    self.progress_value_var.set(0.0)
    self.progress_text_var.set("")
    self._set_convert_busy(True)

    def _run() -> None:
        try:
            output_path = convert_pdf_to_markdown_gemini(
                input_pdf,
                output_dir,
                progress_callback=self._dispatch_gemini_progress,
            )
            self.after(0, partial(_on_done, output_path))
        except Exception as error:
            self.after(0, partial(_on_error, error))

    def _on_done(output_path: str) -> None:
        self._set_convert_busy(False)
        messagebox.showinfo("Thành công", f"Đã tạo file Markdown tại:\n{output_path}")

    def _on_error(error: Exception) -> None:
        self._set_convert_busy(False)
        self._stop_progress()
        self.progress_value_var.set(0.0)
        self.progress_text_var.set("")
        messagebox.showerror(
            "Lỗi xử lý",
            f"Không thể chuyển file PDF sang Markdown (Gemini).\nChi tiết: {error}",
        )

    threading.Thread(target=_run, daemon=True).start()
```

### 4g. Cập nhật hint label
```python
ttk.Label(
    self,
    text="Local: marker GPU. AWS: SageMaker. Unstructured: CPU. Gemini: Vision API (scan PDF).",
).grid(row=4, column=0, sticky="w", pady=(0, 16))
```

---

## [x] Task 5 — Viết Tests

### `tests/utils/test_pdf_tools_gemini.py` ← MỚI

Các test cần cover:

1. `test_missing_api_key_raises_value_error` — thiếu `GEMINI_API_KEY` → `ValueError` trước khi mở PDF
2. `test_missing_input_pdf_raises_value_error` — file không tồn tại
3. `test_missing_output_dir_raises_value_error` — dir không tồn tại
4. `test_convert_calls_extract_per_page` — mock fitz (3 trang) + mock client → `extract_full_page` được gọi 3 lần
5. `test_progress_emits_correct_sequence` — verify: `(0,3)`, `(1,3)`, `(2,3)`, `(3,3)`
6. `test_single_page_error_inserts_comment` — 1 trang raise → output có `<!-- Gemini error: page 1`
7. `test_all_pages_error_raises_runtime_error` — tất cả trang lỗi → `RuntimeError`
8. `test_output_pages_joined_with_separator` — sections joined bằng `\n\n---\n\n`
9. `test_avoids_overwriting_existing_output` — output path tự increment nếu file đã tồn tại

### `tests/utils/test_gemini_vision_client.py` ← THÊM 1 TEST

10. `test_extract_full_page_uses_full_page_prompt` — mock `_client.models.generate_content`, verify arg đầu tiên là `_FULL_PAGE_PROMPT` (không phải `_HEXAGRAM_PROMPT`)

---

## [x] Task 6 — Smoke Test Thủ Công

```bash
# Chạy app
.venv/Scripts/python.exe small_pdf_helpers/main.py

# Chọn PDF scan → Chuyển sang MD (Gemini)
# Verify:
# - Progress bar đếm trang (determinate %)
# - Output .md có nội dung đúng
# - Không crash khi thiếu GEMINI_API_KEY
```
