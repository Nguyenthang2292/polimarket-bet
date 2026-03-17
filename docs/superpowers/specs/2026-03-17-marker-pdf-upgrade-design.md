# Design: Nâng cấp PDF→Markdown bằng marker (GPU)

**Ngày:** 2026-03-17
**Phạm vi:** `src/utils/pdf_tools.py`, `small_pdf_helpers/main.py`, `small_pdf_helpers/pdf_markdown.py`, `pyproject.toml`, `tests/utils/test_pdf_tools.py`

---

## 1. Bối cảnh & Mục tiêu

Pipeline PDF→Markdown hiện tại dùng Tesseract OCR (CPU). Chất lượng bị giới hạn trên: PDF scan thấp, bảng biểu, tiếng Việt, PDF hỗn hợp.

**Mục tiêu:** Thay thế bằng `marker-pdf` — GPU CUDA, layout detection, table recognition, cấu trúc Markdown đầy đủ.

**Ưu tiên:** Chất lượng tối đa. Tốc độ thứ yếu — kể cả CPU fallback với thời gian xử lý dài là chấp nhận được.

**Không rollback:** Pipeline cũ bị xóa hoàn toàn. Khôi phục qua `git revert`.

---

## 2. Kiến trúc

**Loại bỏ hoàn toàn:**
- `pytesseract`, `pypdfium2`, `opencv-python-headless`
- `OCR_MODES`, `OCR_PASS_CONFIGS`, `OCR_RENDER_SCALES`
- `page_needs_ocr`, `_text_quality_score`, `_token_is_anomalous`
- `_preprocess_for_ocr`, `_deskew_image`, `_rotate_image`, `_apply_orientation_correction`
- `_select_best_ocr_text`, `_load_ocr_dependencies`, `_configure_pytesseract`
- `normalize_extracted_text` — `.strip()` per-line corrupt Markdown indentation (list lồng, code block)
- `ocr_page_to_text`

**Giữ lại:** `extract_pdf_page_range`, `resolve_markdown_output_path`, `resolve_pdf_range_output_path`, `_emit_progress`.

---

## 3. Quản lý Models & `configure_marker_env`

### `configure_marker_env()` — spec đầy đủ

```python
def configure_marker_env() -> None:
    """Set HF_HOME trỏ vào MARKER_MODEL_DIR trước khi import marker.

    - Idempotent: gọi nhiều lần không có tác hại.
    - Tự tạo thư mục nếu chưa có (không raise).
    - Mặc định: ./models (relative to CWD khi app khởi động).
    """
    model_dir = _get_marker_model_dir()
    model_dir.mkdir(parents=True, exist_ok=True)
    os.environ["HF_HOME"] = str(model_dir)

def _get_marker_model_dir() -> Path:
    raw = os.environ.get("MARKER_MODEL_DIR", "./models")
    return Path(raw).expanduser().resolve()
```

### Thời điểm gọi

Gọi tại `main()` trong `small_pdf_helpers/main.py`, **trước `tk.Tk()`** và trước mọi import marker:

```python
def main() -> None:
    configure_marker_env()   # phải là dòng đầu tiên
    root = tk.Tk()
    SmallPdfApp(root)
    root.mainloop()
```

### Lazy imports — bắt buộc

Tất cả `import marker.*` phải nằm **bên trong thân hàm** (lazy), không ở top-level module. Điều này đảm bảo `HF_HOME` đã được set trước khi HuggingFace cache khởi tạo.

### Singleton models cache

```python
_marker_models: dict | None = None

def _get_marker_models() -> dict:
    """Load models lần đầu, cache cho các lần sau trong cùng process."""
    global _marker_models
    if _marker_models is None:
        from marker.models import create_model_dict  # lazy
        _marker_models = create_model_dict()
    return _marker_models
```

`create_model_dict()` mất 30–120s lần đầu. Singleton đảm bảo chỉ load một lần dù user convert nhiều file.

### Cấu trúc thư mục

```
project/
├── models/               ← gitignored
│   └── .gitkeep
├── .env                  ← thêm dòng: MARKER_MODEL_DIR=./models
├── .env.example          ← append dòng: MARKER_MODEL_DIR=./models
└── .gitignore            ← thêm: models/*  và  !models/.gitkeep
```

---

## 4. API `convert_pdf_to_markdown`

### Signature mới

```python
def convert_pdf_to_markdown(
    input_pdf: str,
    output_dir: str,
    progress_callback: ProgressCallback | None = None,
) -> str:
```

Xóa: `enable_ocr`, `ocr_lang`, `ocr_mode`, `ocr_render_scale`.

### Luồng xử lý

```python
def convert_pdf_to_markdown(input_pdf, output_dir, progress_callback=None):
    # 1. validate paths
    input_path = Path(input_pdf).expanduser().resolve()
    output_directory = Path(output_dir).expanduser().resolve()
    if not input_path.is_file():
        raise ValueError("File PDF nguồn không tồn tại.")
    if not output_directory.is_dir():
        raise ValueError("Thư mục lưu không tồn tại.")
    if not os.access(output_directory, os.W_OK):
        raise ValueError("Thư mục lưu không có quyền ghi.")

    output_path = resolve_markdown_output_path(str(output_directory), str(input_path))

    # 2. signal start — UI switches to indeterminate
    _emit_progress(progress_callback, 0, 1)

    # 3. load models (singleton) + convert
    from marker.converters.pdf import PdfConverter   # lazy
    from marker.output import text_from_rendered      # lazy

    models = _get_marker_models()
    converter = PdfConverter(artifact_dict=models)
    rendered = converter(str(input_path))
    text, _metadata, _images = text_from_rendered(rendered)

    # 4. handle empty output (steps 5-6 execute unconditionally regardless)
    if not text or not text.strip():
        text = ""

    # 5. write — direct, no normalize (preserves Markdown structure)
    output_path.write_text(text, encoding="utf-8")

    # 6. signal done — always called, even when output is empty
    _emit_progress(progress_callback, 1, 1)
    return str(output_path)
```

**Progress sequence:** luôn đúng 2 lần: `(0, 1)` rồi `(1, 1)` — kể cả khi marker trả về text rỗng.

---

## 5. Thay đổi UI (`small_pdf_helpers/main.py`)

### Xóa

- `ocr_mode_var`, Combobox OCR mode, Label gợi ý Tesseract
- Tham số `ocr_mode=ocr_mode` tại call site `convert_pdf_to_markdown(...)` trong `convert_pdf()`
- Dòng `ocr_mode = self.ocr_mode_var.get().strip() or "accurate"` trong `convert_pdf()`

### `_on_progress` — viết lại hoàn toàn

```python
def _on_progress(self, processed: int, total: int) -> None:
    # Luôn chạy trên main thread (dispatch qua self.after từ worker thread)
    # Không gọi update_idletasks() — không cần vì đã trên main thread
    if processed == 0:
        self.progress_bar.configure(mode="indeterminate")
        self.progress_bar.start(10)
        self.progress_text_var.set("Đang xử lý...")
    else:
        self.progress_bar.stop()
        self.progress_bar.configure(mode="determinate")
        self.progress_value_var.set(100.0)
        self.progress_text_var.set("Hoàn tất chuyển đổi.")
```

### `convert_pdf` — chạy trong thread, callbacks qua `after`

```python
def convert_pdf(self) -> None:
    input_pdf = self.input_pdf_var.get().strip()
    output_dir = self.output_dir_var.get().strip()
    # ... validate inputs, return early on error ...

    self._set_convert_busy(True)
    # Gọi trực tiếp trên main thread để progress bar start ngay lập tức,
    # không chờ worker thread. Khi convert_pdf_to_markdown gọi callback(0,1)
    # sau đó qua after(), _on_progress nhận (0,1) lần thứ hai — điều này
    # idempotent (configure indeterminate + start() trên bar đang chạy là an toàn).
    self._on_progress(0, 1)

    def _run() -> None:
        try:
            output_path = convert_pdf_to_markdown(
                input_pdf,
                output_dir,
                # Worker thread dispatch callback về main thread
                progress_callback=lambda p, t: self.after(0, lambda: self._on_progress(p, t)),
            )
            self.after(0, lambda: _on_done(output_path))
        except Exception as error:
            self.after(0, lambda: _on_error(error))

    def _on_done(output_path: str) -> None:
        self._set_convert_busy(False)
        messagebox.showinfo("Thành công", f"Đã tạo file Markdown tại:\n{output_path}")

    def _on_error(error: Exception) -> None:
        self._set_convert_busy(False)
        self.progress_bar.stop()
        self.progress_bar.configure(mode="determinate")
        self.progress_value_var.set(0.0)
        self.progress_text_var.set("")
        messagebox.showerror("Lỗi xử lý", f"Không thể chuyển file PDF.\nChi tiết: {error}")

    threading.Thread(target=_run, daemon=True).start()
```

**Thread safety:** `_on_progress`, `_on_done`, `_on_error` đều chạy trên main thread qua `self.after(0, ...)`. Worker thread không trực tiếp động tkinter.

**`_set_convert_busy`** được gọi: `True` trước khi start thread, `False` trong `_on_done` và `_on_error` (cả hai path đều re-enable button).

### Label thông tin

Thêm: `"Lần đầu chạy sẽ tải models tự động (~vài GB, cần internet)"`.

---

## 6. Dependencies (`pyproject.toml`)

### Xóa khỏi `[project.dependencies]` và `[project.optional-dependencies.pdf]`

```
pypdfium2  (cả hai section)
pytesseract
opencv-python-headless
```

### Thêm vào `[project.dependencies]`

```
marker-pdf>=1.6.0,<2.0.0
```

API `PdfConverter(artifact_dict=...)`, `create_model_dict()`, `text_from_rendered()` được xác nhận ổn định trong range `>=1.6.0,<2.0.0`.

### Thêm mypy override

```toml
[[tool.mypy.overrides]]
module = ["marker", "marker.*", "surya", "surya.*"]
ignore_missing_imports = true
```

### Torch CUDA — pin trong pyproject.toml

Thêm section mới (chưa có trong file hiện tại):

```toml
[tool.uv.sources]
torch = { url = "https://download.pytorch.org/whl/cu121/torch-2.3.0%2Bcu121-cp312-cp312-win_amd64.whl" }
```

URL format: `https://download.pytorch.org/whl/cu{CUDA_VERSION}/torch-{TORCH_VERSION}%2Bcu{CUDA_VERSION}-cp{PYTHON_VERSION}-cp{PYTHON_VERSION}-win_amd64.whl`. Điều chỉnh CUDA/Torch version nếu cần, giữ Python `cp312` cho project này.

Sau đó chạy `uv sync` để regenerate `uv.lock`. File `uv.lock` đã bị sửa (theo git status) — commit cả `pyproject.toml` và `uv.lock` cùng nhau trong một commit.

---

## 7. Xử lý lỗi

| Tình huống | Hành vi |
|---|---|
| `marker-pdf` chưa cài | `RuntimeError` + hướng dẫn install |
| Không có internet lần đầu | `RuntimeError` từ HuggingFace |
| Cache hỏng / tải dở | `RuntimeError` + hướng dẫn xóa `models/` và chạy lại |
| GPU VRAM thấp | marker tự fallback CPU — không alert, chờ không giới hạn là chấp nhận được |
| marker trả text rỗng | Ghi file Markdown rỗng, không raise |
| PDF corrupt | `ValueError` giữ nguyên |
| Output dir không ghi được | `ValueError` giữ nguyên |

---

## 8. `small_pdf_helpers/pdf_markdown.py` — exports còn lại

```python
from src.utils.pdf_tools import (
    configure_marker_env,
    convert_pdf_to_markdown,
    resolve_markdown_output_path,
)

__all__ = [
    "configure_marker_env",
    "convert_pdf_to_markdown",
    "resolve_markdown_output_path",
]
```

Xóa: `OCR_DEFAULT_MODE`, `OCR_MIN_NON_WHITESPACE_CHARACTERS`, `OCR_MODES`, `normalize_extracted_text`, `ocr_page_to_text`, `page_needs_ocr`.

`extract_pdf_page_range` không export qua `pdf_markdown.py` — `PdfCutterTab` import trực tiếp từ `src.utils.pdf_tools` (không thay đổi).

`configure_marker_env` phải có trong `__all__` của `src/utils/pdf_tools.py` để import chain hoạt động.

---

## 9. Testing

**Progress sequence cần assert:** `[(0, 1), (1, 1)]` — đúng 2 lần theo thứ tự này.

### Xóa

Tất cả test Tesseract/OCR: `_select_best_ocr_text`, `page_needs_ocr`, `ocr_page_to_text`, `_postprocess_ocr_text`, `normalize_extracted_text`.

### Thêm

```python
# test_convert_uses_marker
#   mock PdfConverter + text_from_rendered → verify output file tồn tại, content đúng

# test_convert_reports_progress
#   assert callback sequence == [(0, 1), (1, 1)]

# test_convert_empty_marker_output_writes_empty_file
#   text_from_rendered trả "" → file được ghi, không raise

# test_convert_missing_input
#   ValueError khi input_pdf không tồn tại

# test_convert_missing_output_dir
#   ValueError khi output_dir không tồn tại

# test_convert_marker_not_installed
#   RuntimeError khi import marker raise ImportError
#   Mock target: patch.dict(sys.modules, {"marker.converters.pdf": None, "marker.output": None})
#   vì imports là lazy bên trong hàm — sys.modules patch là cách duy nhất intercept chúng
```

### Giữ nguyên

- `test_extract_pdf_page_range_writes_selected_pages`
- `test_extract_pdf_page_range_validates_bounds`
- `build_text_pdf()` helper

---

## 10. Checklist triển khai

- [ ] Thêm `models/*` và `!models/.gitkeep` vào `.gitignore`, tạo `models/.gitkeep`
- [ ] Append `MARKER_MODEL_DIR=./models` vào `.env.example` (file có sẵn)
- [ ] Viết lại `src/utils/pdf_tools.py`: xóa Tesseract pipeline, thêm `configure_marker_env`, singleton `_get_marker_models`, lazy imports marker
- [ ] Cập nhật `small_pdf_helpers/pdf_markdown.py`: chỉ giữ 3 exports (Mục 8)
- [ ] Cập nhật `small_pdf_helpers/main.py`:
  - Gọi `configure_marker_env()` tại đầu `main()`
  - Xóa `ocr_mode_var`, Combobox, Label Tesseract
  - Xóa dòng `ocr_mode = self.ocr_mode_var.get()...` và `ocr_mode=ocr_mode` tại call site
  - Viết lại `_on_progress` (indeterminate logic)
  - Viết lại `convert_pdf` với threading + `_on_done` / `_on_error`
  - Thêm label thông tin models
- [ ] Cập nhật `pyproject.toml`: xóa 3 deps cũ (cả main và pdf optional), thêm `marker-pdf`, thêm mypy override, thêm torch CUDA source
- [ ] Pin torch CUDA, chạy `uv sync` để cập nhật `uv.lock`
- [ ] Viết lại `tests/utils/test_pdf_tools.py`
