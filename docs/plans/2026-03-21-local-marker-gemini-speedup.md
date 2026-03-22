# Design: Local Marker — Gemini Repair + VRAM-Aware Speed Boost

**Ngày:** 2026-03-21
**Status:** Ready for implementation

---

## Understanding Summary

- **Đang xây dựng:** Tích hợp Gemini Vision repair vào nhánh Local (marker-pdf) + tự động tối ưu tốc độ dựa trên VRAM GPU
- **Tại sao:** PDF scan thuần khiến marker phải OCR toàn bộ mỗi trang → chậm; hexagram tables bị vỡ sau OCR nhưng Local không có bước repair như AWS
- **Cho ai:** User chạy button "Chuyển sang MD (Local)" trong `SmallPdfApp`
- **Constraints:**
  - `GeminiVisionClient` + `repair_hexagram_tables` đã có sẵn → tái sử dụng hoàn toàn
  - Gemini repair: best-effort, auto-skip nếu thiếu `GEMINI_API_KEY`
  - Auto-detect VRAM → chọn `batch_multiplier` + `workers` phù hợp
  - **Không thay đổi UI** — button giữ nguyên, behavior nâng cấp ngầm
- **Non-goals:** Không thêm button/checkbox mới; không ảnh hưởng luồng AWS hay Unstructured; không sửa `pdf_hexagram_repair.py` hay `gemini_vision_client.py`

---

## Assumptions

1. VRAM threshold: `< 6 GB` → mặc định, `6–12 GB` → batch×2, `≥ 12 GB` → batch×4
2. `torch` đã có sẵn trong venv (marker-pdf phụ thuộc torch)
3. Số workers: `2` (low VRAM) hoặc `4` (high VRAM)
4. Gemini text messages trong local mode → `None` (silent), không bridge lên UI
5. `_emit_progress(progress_callback, 1, 1)` được gọi **sau cả hai bước** (marker + repair)

---

## Decision Log

| # | Quyết định | Alternatives | Lý do |
|---|---|---|---|
| 1 | Extract shared `pdf_gemini_repair_runner.py` | Duplicate code trong aws + local | Single source of truth |
| 2 | VRAM threshold 6 GB / 12 GB | 4 GB/8 GB, runtime benchmark | Phổ biến cho GPU gaming/workstation |
| 3 | Gemini text messages → `None` (silent local) | Bridge qua `progress_text_var` | Không thay đổi UI, giữ đúng option A đã chọn |
| 4 | VRAM detect wrap `try/except` | Hard require torch | An toàn khi chạy CPU-only |
| 5 | `_emit_progress(1,1)` sau **cả hai bước** | Emit sau marker, emit lại sau repair | Giữ nguyên contract với UI layer, progress bar không nhảy 2 lần |

---

## Files Thay Đổi

```
src/utils/
├── pdf_gemini_repair_runner.py   ← TẠO MỚI
├── pdf_tools.py                  ← SỬA: thêm VRAM helpers + repair call
└── pdf_tools_aws.py              ← SỬA NHỎ: import từ shared module thay vì local def

tests/utils/
├── test_pdf_tools.py             ← SỬA: thêm 3 test cases mới
└── test_pdf_gemini_repair_runner.py  ← TẠO MỚI
```

---

## Task Checklist

### [x] Task 1 — Tạo `src/utils/pdf_gemini_repair_runner.py`

**File mới**, extract và generalize `_repair_with_gemini()` từ `pdf_tools_aws.py`:

```python
from __future__ import annotations

import os
from pathlib import Path
from typing import Callable

_StatusCallback = Callable[[str], None] | None


def _emit(callback: _StatusCallback, message: str) -> None:
    if callback is None:
        return
    try:
        callback(message)
    except Exception:
        return


def repair_with_gemini(
    input_pdf: str,
    md_path: Path,
    progress_callback: _StatusCallback = None,
) -> None:
    """Best-effort Gemini Vision repair cho hexagram tables.

    Silent skip nếu thiếu GEMINI_API_KEY hoặc bất kỳ lỗi nào.
    Dùng chung cho cả Local (marker) và AWS.
    """
    api_key = os.environ.get("GEMINI_API_KEY", "")
    if not api_key:
        _emit(progress_callback, "Bỏ qua Gemini fix: thiếu GEMINI_API_KEY.")
        return

    try:
        from src.utils.gemini_vision_client import GeminiVisionClient  # noqa: PLC0415
        from src.utils.pdf_hexagram_repair import repair_hexagram_tables  # noqa: PLC0415

        client = GeminiVisionClient(api_key=api_key)
        repair_hexagram_tables(
            md_path=md_path,
            pdf_path=Path(input_pdf),
            client=client,
            progress_cb=lambda msg: _emit(progress_callback, msg),
        )
    except Exception as error:
        _emit(progress_callback, f"Gemini fix thất bại (bỏ qua): {error}")


__all__ = ["repair_with_gemini"]
```

---

### [x] Task 2 — Sửa `src/utils/pdf_tools_aws.py`

Xóa `_repair_with_gemini()` cũ (dòng 122–144), thay bằng import từ shared module:

```python
# Xóa toàn bộ def _repair_with_gemini(...) cũ

# Thêm import ở đầu file (cùng nhóm src imports):
from src.utils.pdf_gemini_repair_runner import repair_with_gemini as _repair_with_gemini
```

Tất cả call site `_repair_with_gemini(str(input_path), output_path, progress_callback)` giữ nguyên — signature tương thích.

> ⚠️ Chú ý: `pdf_tools_aws.py` truyền `progress_callback` kiểu `Callable[[str], None]` — đúng với signature mới.

---

### [x] Task 3 — Sửa `src/utils/pdf_tools.py`

**3a. Thêm 2 helper functions** (sau phần `_emit_progress`):

```python
def _detect_vram_gb() -> float:
    """Trả về VRAM GPU đầu tiên (GB). Trả 0.0 nếu không có GPU hoặc torch lỗi."""
    try:
        import torch  # noqa: PLC0415
        if torch.cuda.is_available():
            return torch.cuda.get_device_properties(0).total_memory / (1024 ** 3)
    except Exception:
        pass
    return 0.0


def _get_marker_config(vram_gb: float) -> dict:
    """Trả dict config cho PdfConverter dựa trên VRAM khả dụng."""
    if vram_gb >= 12:
        return {"batch_multiplier": 4, "workers": 4}
    if vram_gb >= 6:
        return {"batch_multiplier": 2, "workers": 4}
    return {"batch_multiplier": 1, "workers": 2}
```

**3b. Cập nhật `convert_pdf_to_markdown()`** — thay đoạn converter hiện tại:

```python
# Trước (cũ):
models = _get_marker_models()
converter = PdfConverter(artifact_dict=models)
rendered = converter(str(input_path))
text, _metadata, _images = text_from_rendered(rendered)

# Sau (mới):
models = _get_marker_models()
vram_gb = _detect_vram_gb()
marker_config = _get_marker_config(vram_gb)

try:
    converter = PdfConverter(artifact_dict=models, config=marker_config)
except TypeError:
    # Fallback nếu version marker không nhận config keyword
    converter = PdfConverter(artifact_dict=models)

rendered = converter(str(input_path))
text, _metadata, _images = text_from_rendered(rendered)
```

**3c. Thêm Gemini repair** — sau `output_path.write_text(...)`, trước `_emit_progress(progress_callback, 1, 1)`:

```python
output_path.write_text(text, encoding="utf-8")

# Gemini repair (best-effort, silent trong local mode)
from src.utils.pdf_gemini_repair_runner import repair_with_gemini  # noqa: PLC0415
repair_with_gemini(str(input_path), output_path, progress_callback=None)

# Signal done — sau cả marker + repair
_emit_progress(progress_callback, 1, 1)
return str(output_path)
```

---

### [x] Task 4 — Tạo `tests/utils/test_pdf_gemini_repair_runner.py`

```python
import os
from pathlib import Path
from unittest.mock import MagicMock, patch

from src.utils.pdf_gemini_repair_runner import repair_with_gemini


class TestRepairWithGemini:
    def test_skips_without_api_key(self):
        """Không có GEMINI_API_KEY → return sớm, không import GeminiVisionClient."""
        with patch.dict(os.environ, {}, clear=True):
            # Không raise, không gọi gì
            repair_with_gemini("input.pdf", Path("out.md"), progress_callback=None)

    def test_emits_skip_message_to_callback(self):
        """Không có key → callback nhận message bỏ qua."""
        messages = []
        with patch.dict(os.environ, {}, clear=True):
            repair_with_gemini("input.pdf", Path("out.md"), progress_callback=messages.append)
        assert any("GEMINI_API_KEY" in m for m in messages)

    def test_calls_repair_hexagram_tables_when_key_present(self, tmp_path):
        """Có key → gọi repair_hexagram_tables đúng args."""
        md = tmp_path / "out.md"
        md.write_text("test content", encoding="utf-8")

        with patch.dict(os.environ, {"GEMINI_API_KEY": "fake-key"}):
            with patch("src.utils.pdf_gemini_repair_runner.GeminiVisionClient") as mock_client_cls:
                with patch("src.utils.pdf_gemini_repair_runner.repair_hexagram_tables") as mock_repair:
                    repair_with_gemini("input.pdf", md)

        mock_repair.assert_called_once()
        call_kwargs = mock_repair.call_args.kwargs
        assert call_kwargs["md_path"] == md
        assert call_kwargs["pdf_path"] == Path("input.pdf")

    def test_swallows_exceptions_silently(self, tmp_path):
        """Exception trong repair → không propagate ra ngoài."""
        md = tmp_path / "out.md"
        md.write_text("content", encoding="utf-8")

        with patch.dict(os.environ, {"GEMINI_API_KEY": "fake-key"}):
            with patch("src.utils.pdf_gemini_repair_runner.GeminiVisionClient", side_effect=RuntimeError("boom")):
                repair_with_gemini("input.pdf", md)  # không raise
```

---

### [x] Task 5 — Thêm tests vào `tests/utils/test_pdf_tools.py`

```python
from unittest.mock import patch

from src.utils.pdf_tools import _detect_vram_gb, _get_marker_config


class TestDetectVramGb:
    def test_no_gpu_returns_zero(self):
        with patch("torch.cuda.is_available", return_value=False):
            assert _detect_vram_gb() == 0.0

    def test_torch_import_error_returns_zero(self):
        with patch.dict("sys.modules", {"torch": None}):
            assert _detect_vram_gb() == 0.0

    def test_with_gpu_returns_vram(self):
        mock_props = type("P", (), {"total_memory": 8 * 1024 ** 3})()
        with patch("torch.cuda.is_available", return_value=True):
            with patch("torch.cuda.get_device_properties", return_value=mock_props):
                assert _detect_vram_gb() == pytest.approx(8.0, rel=0.01)


class TestGetMarkerConfig:
    @pytest.mark.parametrize("vram_gb,expected_multiplier,expected_workers", [
        (0.0, 1, 2),    # CPU only
        (4.0, 1, 2),    # < 6 GB
        (6.0, 2, 4),    # đúng ngưỡng 6 GB
        (8.0, 2, 4),    # 6–12 GB
        (12.0, 4, 4),   # đúng ngưỡng 12 GB
        (16.0, 4, 4),   # > 12 GB
    ])
    def test_thresholds(self, vram_gb, expected_multiplier, expected_workers):
        config = _get_marker_config(vram_gb)
        assert config["batch_multiplier"] == expected_multiplier
        assert config["workers"] == expected_workers
```

---

## Luồng Tổng Thể Sau Khi Implement

```
convert_pdf_to_markdown(input_pdf, output_dir)
    │
    ├── validate inputs
    ├── _emit_progress(0, 1)          → UI: progress bar indeterminate "Đang xử lý..."
    ├── _detect_vram_gb()             → e.g. 8.0 GB
    ├── _get_marker_config(8.0)       → {batch_multiplier: 2, workers: 4}
    ├── PdfConverter(config=...)      → marker chạy nhanh hơn
    ├── text_from_rendered()
    ├── output_path.write_text()
    ├── repair_with_gemini(...)       → Gemini fix bảng quẻ (silent nếu thiếu key)
    └── _emit_progress(1, 1)          → UI: "Hoàn tất chuyển đổi."
```

---

## Smoke Test Thủ Công

Sau khi implement, chạy app và kiểm tra:

- [ ] Chọn PDF scan → bấm "Chuyển sang MD (Local)" → thấy kết quả nhanh hơn trước
- [ ] File `.md` output có bảng quẻ được fix (nếu có `GEMINI_API_KEY` trong `.env`)
- [ ] Xóa `GEMINI_API_KEY` khỏi `.env` → vẫn chạy bình thường, không có bảng quẻ fix
- [ ] Button "Chuyển sang MD (AWS)" vẫn hoạt động đúng (không bị ảnh hưởng)
- [ ] Button "Chuyển sang MD (Unstructured)" vẫn hoạt động đúng
