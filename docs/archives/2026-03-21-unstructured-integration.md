# Design: Tích hợp Unstructured.io vào small_pdf_helpers

**Ngày:** 2026-03-21
**Status:** Implemented ✅ (2026-03-21)

---

## Understanding Summary

- **Đang xây dựng:** Thêm Unstructured.io làm option thứ 3 trong Tab 2 (PDF → Markdown) của `small_pdf_helpers`
- **Mục đích:** Cung cấp path xử lý PDF không cần GPU, khởi động nhanh, chạy trên mọi máy và server
- **Đối tượng:** Người dùng không có GPU, hoặc chạy trên server/cloud thường
- **Output:** File `.md` dùng Unstructured chunking `by_title` (default) → feed vào LLM context
- **Cài đặt:** `unstructured[pdf]` local, strategy `fast` (pdfminer, không cần detectron2/GPU)
- **Tích hợp UI:** Tab 2 thêm radio button thứ 3: `Local (marker)` / `AWS` / `Unstructured (local)`
- **Non-goal:** Không thay thế marker-pdf, không dùng vector DB, không chunking theo token

---

## Assumptions

- `strategy="fast"` (pdfminer-based) đủ chất lượng cho tài liệu có text layer
- PDF scan (ảnh, không có text layer) không được hỗ trợ bởi option này — user dùng marker hoặc AWS
- `chunk_by_title` là default; chunking strategy có thể cấu hình thêm sau
- `unstructured[pdf]` không kéo theo detectron2 khi chỉ dùng `strategy="fast"`

---

## Decision Log

| # | Quyết định | Alternatives | Lý do chọn |
|---|-----------|--------------|------------|
| 1 | Thêm option thứ 3 trong Tab 2 | Thay thế marker, Tab mới | Không phá vỡ workflow hiện tại |
| 2 | `strategy="fast"` (pdfminer) | `hi_res` (detectron2) | Mục tiêu chính là không cần GPU |
| 3 | `chunk_by_title` làm default | `basic`, user-selectable | Tự nhiên nhất cho tài liệu có cấu trúc, configurable sau |
| 4 | Import lazy trong hàm xử lý | Import top-level | Không làm chậm startup app |
| 5 | `optional-dependencies` riêng | Thêm vào core deps | Không bắt buộc user không cần tính năng này |
| 6 | Signature đồng nhất `convert_pdf_to_markdown` | Tên khác nhau per module | UI code gọi đồng nhất, dễ bảo trì |

---

## Final Design

### 1. Module mới: `src/utils/pdf_tools_unstructured.py`

```python
from pathlib import Path
from unstructured.partition.pdf import partition_pdf
from unstructured.chunking.title import chunk_by_title


def convert_pdf_to_markdown(pdf_path: str | Path, output_path: str | Path) -> str:
    """Convert PDF to Markdown using Unstructured (no GPU required).

    Uses strategy='fast' (pdfminer) — no detectron2/GPU needed.
    Chunks by title, each chunk becomes a Markdown section.
    """
    try:
        elements = partition_pdf(filename=str(pdf_path), strategy="fast")
    except Exception as e:
        raise RuntimeError(f"Unstructured failed to parse PDF: {e}") from e

    chunks = chunk_by_title(elements)

    if not chunks:
        raise ValueError("No content extracted from PDF.")

    md_sections = [chunk.text for chunk in chunks if chunk.text.strip()]
    markdown = "\n\n---\n\n".join(md_sections)

    Path(output_path).write_text(markdown, encoding="utf-8")
    return markdown
```

### 2. UI changes: `small_pdf_helpers/main.py`

Trong `_build_tab2()`, thêm radio button thứ 3:

```python
tk.Radiobutton(frame, text="Unstructured (local, không cần GPU)",
               variable=self.mode_var, value="unstructured").pack(anchor="w")
```

Trong `_run_conversion()`:

```python
elif mode == "unstructured":
    from src.utils.pdf_tools_unstructured import convert_pdf_to_markdown
```

### 3. Dependencies: `pyproject.toml`

```toml
[project.optional-dependencies]
pdf = [
    "marker-pdf>=1.6.0,<2.0.0",
]
pdf-unstructured = [
    "unstructured[pdf]>=0.16.0",
]
```

Cài:
```bash
uv pip install ".[pdf-unstructured]"
```

### 4. Tests: `tests/utils/test_pdf_tools_unstructured.py`

```python
def test_convert_pdf_basic(tmp_path, sample_pdf):
    output = tmp_path / "output.md"
    result = convert_pdf_to_markdown(sample_pdf, output)
    assert output.exists()
    assert len(result) > 0

def test_convert_pdf_sections_separated(tmp_path, sample_pdf_with_headings):
    output = tmp_path / "output.md"
    result = convert_pdf_to_markdown(sample_pdf_with_headings, output)
    assert "---" in result

def test_convert_pdf_empty_raises(tmp_path, empty_pdf):
    with pytest.raises(ValueError, match="No content extracted"):
        convert_pdf_to_markdown(empty_pdf, tmp_path / "out.md")

def test_convert_bad_file_raises(tmp_path):
    with pytest.raises(RuntimeError):
        convert_pdf_to_markdown("nonexistent.pdf", tmp_path / "out.md")
```

---

## Implementation Plan

1. ✅ DONE — Thêm `pdf-unstructured` vào `pyproject.toml`
2. ✅ DONE — Tạo `src/utils/pdf_tools_unstructured.py`
3. ✅ DONE — Viết tests trong `tests/utils/test_pdf_tools_unstructured.py`
4. ✅ DONE — Update `small_pdf_helpers/main.py` — thêm option Unstructured + dispatch
5. ✅ DONE — Update `small_pdf_helpers/pdf_markdown.py` — export thêm nếu cần
6. ✅ DONE — Smoke test thủ công với file PDF thật

