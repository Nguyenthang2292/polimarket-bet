# Design: Nâng cấp PDF→Markdown bằng marker (GPU)

**Ngày:** 2026-03-17
**Phạm vi:** `src/utils/pdf_tools.py`, `small_pdf_helpers/main.py`, `pyproject.toml`, `tests/utils/test_pdf_tools.py`

---

## 1. Bối cảnh & Mục tiêu

Pipeline PDF→Markdown hiện tại dùng Tesseract OCR (CPU) với OpenCV preprocessing và nhiều pass PSM. Chất lượng bị giới hạn trên các loại PDF phức tạp:

- PDF scan chất lượng thấp
- Bảng biểu và layout nhiều cột
- Tiếng Việt với font đặc biệt
- PDF hỗn hợp text layer + scan

**Mục tiêu:** Thay thế toàn bộ pipeline OCR bằng `marker-pdf` — thư viện PDF→Markdown chuyên dụng dùng Surya OCR (PyTorch, GPU CUDA), nhận dạng layout, nhận dạng bảng biểu, bảo toàn cấu trúc tài liệu (heading, table, list).

**Ưu tiên:** Chất lượng tối đa. Tốc độ là thứ yếu.

---

## 2. Kiến trúc

### Pipeline mới

```
convert_pdf_to_markdown(input_pdf, output_dir)
        │
        └─► marker PdfConverter
                ├── Surya OCR (GPU CUDA)
                ├── Layout detection (heading, paragraph, list, table, figure)
                ├── Table recognition → Markdown table
                └── Reading order correction
                        │
                        └─► Markdown output
```

### Loại bỏ hoàn toàn

- `pytesseract` và Tesseract binary
- `pypdfium2` (render ảnh)
- `opencv-python-headless` (preprocessing)
- `OCR_MODES`, `OCR_PASS_CONFIGS`, `OCR_RENDER_SCALES`
- `page_needs_ocr`, `_text_quality_score`, `_token_is_anomalous`
- `_preprocess_for_ocr`, `_deskew_image`, `_rotate_image`
- `_apply_orientation_correction`, `_select_best_ocr_text`
- `_load_ocr_dependencies`, `_configure_pytesseract`
- `ocr_page_to_text` (public function)

### Giữ lại

- `normalize_extracted_text` — chuẩn hóa output cuối
- `extract_pdf_page_range` — chức năng cắt PDF độc lập
- `resolve_markdown_output_path`, `resolve_pdf_range_output_path`
- `_emit_progress`

---

## 3. Quản lý Models

### Nguyên tắc

- Models **không được commit vào git**
- Lưu tại thư mục local, cấu hình qua biến môi trường `MARKER_MODEL_DIR`
- `marker` dùng HuggingFace Hub → set `HF_HOME` trỏ vào `MARKER_MODEL_DIR` trước khi load

### Cấu trúc thư mục

```
project/
├── models/               ← models marker (gitignored)
│   └── .gitkeep          ← giữ thư mục trong git
├── .env                  ← MARKER_MODEL_DIR=./models
├── .env.example          ← MARKER_MODEL_DIR=./models
└── .gitignore            ← thêm: models/*  và  !models/.gitkeep
```

### Đọc cấu hình

```python
def _get_marker_model_dir() -> Path:
    raw = os.environ.get("MARKER_MODEL_DIR", "./models")
    return Path(raw).expanduser().resolve()
```

`HF_HOME` được set ngay trước khi import marker, đảm bảo HuggingFace download vào đúng thư mục.

---

## 4. API

### `convert_pdf_to_markdown` — signature mới

```python
def convert_pdf_to_markdown(
    input_pdf: str,
    output_dir: str,
    progress_callback: ProgressCallback | None = None,
) -> str:
```

Các tham số bị xóa: `enable_ocr`, `ocr_lang`, `ocr_mode`, `ocr_render_scale`.

### Luồng xử lý

1. Validate `input_pdf` tồn tại, `output_dir` tồn tại và có quyền ghi
2. `_emit_progress(callback, 0, 1)`
3. Set `HF_HOME`, import và khởi tạo `PdfConverter` với model dir
4. Gọi converter trên toàn bộ file PDF
5. Chuẩn hóa output qua `normalize_extracted_text`
6. Ghi ra `output_path`
7. `_emit_progress(callback, 1, 1)`
8. Return `str(output_path)`

### `ocr_page_to_text`

Hàm này bị xóa khỏi public API. Xóa khỏi `__all__` và khỏi `small_pdf_helpers/pdf_markdown.py`.

---

## 5. Thay đổi UI (`small_pdf_helpers/main.py`)

| Thành phần | Hành động |
|---|---|
| Combobox OCR mode | Xóa |
| Label gợi ý cài Tesseract | Xóa |
| Progress bar | Chuyển sang `indeterminate` mode trong lúc xử lý, 100% khi xong |
| Label progress text | Hiển thị `"Đang xử lý..."` → `"Hoàn tất chuyển đổi."` |
| Label thông tin mới | Thêm: *"Lần đầu chạy sẽ tải models tự động (~vài GB)"* |

Progress bar dùng `indeterminate` vì marker không expose per-page callback.

---

## 6. Dependencies (`pyproject.toml`)

### Xóa khỏi `[project.dependencies]`

```
pytesseract>=0.3.13
opencv-python-headless>=4.10.0
```

`pypdfium2` có thể giữ nếu dùng ở nơi khác, ngược lại xóa luôn.

### Thêm vào `[project.dependencies]`

```
marker-pdf>=1.0.0
```

`marker-pdf` kéo theo `torch`, `surya-ocr`, `transformers` tự động.

### Xóa khỏi `[project.optional-dependencies.pdf]`

```
pypdfium2>=4.30.0
pytesseract>=0.3.13
opencv-python-headless>=4.10.0
```

Thay bằng:

```
marker-pdf>=1.0.0
```

---

## 7. Xử lý lỗi

| Tình huống | Loại lỗi | Thông báo |
|---|---|---|
| `marker-pdf` chưa cài | `RuntimeError` | Hướng dẫn `pip install marker-pdf` |
| Models chưa download, không có internet | `RuntimeError` | Báo cần kết nối internet lần đầu để tải models |
| GPU không đủ VRAM | Không cần xử lý | marker tự fallback CPU |
| PDF corrupt / không đọc được | `ValueError` | Giữ nguyên thông báo hiện tại |
| Thư mục output không có quyền ghi | `ValueError` | Giữ nguyên |

---

## 8. Testing

### Xóa

Tất cả test liên quan đến Tesseract mock, OCR pass, `_select_best_ocr_text`, `page_needs_ocr`, `ocr_page_to_text`.

### Thêm

```python
# test_convert_uses_marker        — mock PdfConverter, verify output path và content
# test_convert_reports_progress   — verify callback(0,1) và callback(1,1) được gọi
# test_convert_missing_input      — ValueError khi file không tồn tại
# test_convert_missing_output_dir — ValueError khi output_dir không tồn tại
# test_convert_marker_not_installed — RuntimeError khi import marker thất bại
```

### Giữ nguyên

- `test_extract_pdf_page_range_writes_selected_pages`
- `test_extract_pdf_page_range_validates_bounds`
- `build_text_pdf()` helper

Không có test nào chạy marker thật — toàn bộ dùng `unittest.mock.patch` trên `marker.converters.pdf.PdfConverter`.

---

## 9. Checklist triển khai

- [ ] Thêm `models/` vào `.gitignore`, tạo `models/.gitkeep`
- [ ] Cập nhật `.env.example` với `MARKER_MODEL_DIR=./models`
- [ ] Viết lại `src/utils/pdf_tools.py`
- [ ] Cập nhật `small_pdf_helpers/pdf_markdown.py` (xóa export cũ)
- [ ] Cập nhật `small_pdf_helpers/main.py` (xóa OCR mode UI)
- [ ] Cập nhật `pyproject.toml` và `uv.lock`
- [ ] Viết lại `tests/utils/test_pdf_tools.py`
