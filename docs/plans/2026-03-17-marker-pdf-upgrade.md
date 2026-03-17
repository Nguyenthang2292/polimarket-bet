# Marker PDF Upgrade Implementation Plan

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Replace the Tesseract OCR pipeline in `pdf_tools.py` with `marker-pdf` (GPU-accelerated) for higher-quality PDF→Markdown conversion with layout and table support.

**Architecture:** `convert_pdf_to_markdown` delegates entirely to `marker.converters.pdf.PdfConverter`; models are loaded once per process via a module-level singleton and stored in a gitignored `models/` directory pointed to by `HF_HOME`. The UI runs conversion in a daemon thread to avoid blocking tkinter.

**Tech Stack:** `marker-pdf>=1.6.0,<2.0.0`, PyTorch (CUDA), `threading`, `tkinter`

**Spec:** `docs/superpowers/specs/2026-03-17-marker-pdf-upgrade-design.md`

---

## ✅ Task 1: Infrastructure — gitignore, models dir, env, pyproject.toml

**Files:**
- Modify: `.gitignore`
- Create: `models/.gitkeep`
- Modify: `.env.example`
- Modify: `pyproject.toml`

No tests for this task — pure config changes.

---

**Step 1: Add models/ to .gitignore**

Open `.gitignore` and append these two lines at the end:

```
models/*
!models/.gitkeep
```

---

**Step 2: Create models/.gitkeep**

```bash
mkdir -p models && touch models/.gitkeep
```

Verify: `ls models/` should show `.gitkeep`.

---

**Step 3: Append MARKER_MODEL_DIR to .env.example**

Open `.env.example` and append at the end:

```
MARKER_MODEL_DIR=./models
```

---

**Step 4: Update pyproject.toml — remove old deps from [project.dependencies]**

In `pyproject.toml`, inside `[project.dependencies]`, remove these three lines:

```
"pypdfium2>=5.6.0",
"pytesseract>=0.3.13",
"opencv-python-headless>=4.10.0",
```

Replace with:

```
"marker-pdf>=1.6.0,<2.0.0",
```

---

**Step 5: Update pyproject.toml — update [project.optional-dependencies.pdf]**

Change the `pdf` optional block from:

```toml
pdf = [
    "pypdfium2>=4.30.0",
    "pytesseract>=0.3.13",
    "opencv-python-headless>=4.10.0",
]
```

To:

```toml
pdf = [
    "marker-pdf>=1.6.0,<2.0.0",
]
```

---

**Step 6: Add mypy overrides for marker/surya**

In `pyproject.toml`, after the existing `[[tool.mypy.overrides]]` block for `dearpygui`, add:

```toml
[[tool.mypy.overrides]]
module = ["marker", "marker.*", "surya", "surya.*"]
ignore_missing_imports = true
```

---

**Step 7: Add torch CUDA source**

Append at the end of `pyproject.toml`:

```toml
[tool.uv.sources]
torch = { url = "https://download.pytorch.org/whl/cu121/torch-2.3.0%2Bcu121-cp312-cp312-win_amd64.whl" }
```

> Note: Adjust `cu121` to match your CUDA version (check with `nvidia-smi`). For CUDA 12.4 use `cu124`, for 11.8 use `cu118`.

---

**Step 8: Commit infrastructure**

```bash
git add .gitignore models/.gitkeep .env.example pyproject.toml
git commit -m "chore: set up marker-pdf infrastructure (gitignore, deps, torch CUDA)"
```

---

## ✅ Task 2: Write the new tests (TDD — they must fail now)

**Files:**
- Rewrite: `tests/utils/test_pdf_tools.py`

These tests are written against the **new** API. They will fail because `pdf_tools.py` still has the old implementation. That is expected and correct.

---

**Step 1: Replace the entire test file**

Overwrite `tests/utils/test_pdf_tools.py` with:

```python
from __future__ import annotations

import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any
import unittest
from unittest.mock import MagicMock, call, patch

from pypdf import PdfReader

from src.utils.pdf_tools import (
    convert_pdf_to_markdown,
    extract_pdf_page_range,
    resolve_markdown_output_path,
)


def build_text_pdf(pages: list[str]) -> bytes:
    objects: list[bytes] = [b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n"]

    kids = [f"{4 + index * 2} 0 R".encode() for index in range(len(pages))]
    kids_value = b"[" + b" ".join(kids) + b"]"
    objects.append(
        b"2 0 obj\n<< /Type /Pages /Kids "
        + kids_value
        + f" /Count {len(pages)} >>\nendobj\n".encode()
    )
    objects.append(b"3 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>\nendobj\n")

    for index, text in enumerate(pages):
        page_object_id = 4 + index * 2
        content_object_id = page_object_id + 1
        escaped_text = text.replace("\\", r"\\").replace("(", r"\(").replace(")", r"\)")
        stream = f"BT\n/F1 18 Tf\n72 720 Td\n({escaped_text}) Tj\nET\n".encode("latin-1")
        objects.append(
            (
                f"{page_object_id} 0 obj\n"
                f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
                f"/Contents {content_object_id} 0 R /Resources << /Font << /F1 3 0 R >> >> >>\n"
                "endobj\n"
            ).encode()
        )
        objects.append(
            f"{content_object_id} 0 obj\n<< /Length {len(stream)} >>\nstream\n".encode()
            + stream
            + b"endstream\nendobj\n"
        )

    pdf = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets = [0]

    for obj in objects:
        offsets.append(len(pdf))
        pdf.extend(obj)

    startxref = len(pdf)
    pdf.extend(f"xref\n0 {len(objects) + 1}\n".encode())
    pdf.extend(b"0000000000 65535 f \n")

    for offset in offsets[1:]:
        pdf.extend(f"{offset:010d} 00000 n \n".encode())

    pdf.extend(
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{startxref}\n%%EOF\n".encode()
    )
    return bytes(pdf)


def _make_marker_mocks(text_output: str = "# Title\n\nHello marker") -> dict[str, Any]:
    """Build a sys.modules patch dict that fakes the marker library."""
    mock_rendered = MagicMock()

    mock_output_mod = MagicMock()
    mock_output_mod.text_from_rendered.return_value = (text_output, {}, {})

    mock_converter_instance = MagicMock(return_value=mock_rendered)
    mock_converters_pdf_mod = MagicMock()
    mock_converters_pdf_mod.PdfConverter = MagicMock(return_value=mock_converter_instance)

    mock_models_mod = MagicMock()
    mock_models_mod.create_model_dict.return_value = {"model": "stub"}

    return {
        "marker": MagicMock(),
        "marker.converters": MagicMock(),
        "marker.converters.pdf": mock_converters_pdf_mod,
        "marker.output": mock_output_mod,
        "marker.models": mock_models_mod,
    }


import src.utils.pdf_tools as _pdf_tools_module


def _reset_singleton() -> None:
    """Clear the module-level models cache between tests."""
    _pdf_tools_module._marker_models = None


class ConvertPdfToMarkdownTests(unittest.TestCase):
    def setUp(self) -> None:
        _reset_singleton()

    def test_convert_uses_marker_and_writes_output(self) -> None:
        mocks = _make_marker_mocks("# Hello\n\nContent from marker")
        with TemporaryDirectory() as temp_dir:
            workspace = Path(temp_dir)
            input_pdf = workspace / "sample.pdf"
            input_pdf.write_bytes(build_text_pdf(["page one"]))

            with patch.dict(sys.modules, mocks):
                output_path = Path(convert_pdf_to_markdown(str(input_pdf), str(workspace)))

            self.assertTrue(output_path.exists())
            content = output_path.read_text(encoding="utf-8")
            self.assertIn("Content from marker", content)
            self.assertEqual(output_path.suffix, ".md")

    def test_convert_reports_progress_sequence(self) -> None:
        mocks = _make_marker_mocks()
        with TemporaryDirectory() as temp_dir:
            workspace = Path(temp_dir)
            input_pdf = workspace / "sample.pdf"
            input_pdf.write_bytes(build_text_pdf(["page"]))
            events: list[tuple[int, int]] = []

            with patch.dict(sys.modules, mocks):
                convert_pdf_to_markdown(
                    str(input_pdf),
                    str(workspace),
                    progress_callback=lambda p, t: events.append((p, t)),
                )

        self.assertEqual(events, [(0, 1), (1, 1)])

    def test_convert_empty_marker_output_writes_empty_file(self) -> None:
        mocks = _make_marker_mocks(text_output="")
        with TemporaryDirectory() as temp_dir:
            workspace = Path(temp_dir)
            input_pdf = workspace / "sample.pdf"
            input_pdf.write_bytes(build_text_pdf(["page"]))

            with patch.dict(sys.modules, mocks):
                output_path = Path(convert_pdf_to_markdown(str(input_pdf), str(workspace)))

        self.assertTrue(output_path.exists())
        self.assertEqual(output_path.read_text(encoding="utf-8"), "")

    def test_convert_still_emits_done_progress_on_empty_output(self) -> None:
        mocks = _make_marker_mocks(text_output="")
        with TemporaryDirectory() as temp_dir:
            workspace = Path(temp_dir)
            input_pdf = workspace / "sample.pdf"
            input_pdf.write_bytes(build_text_pdf(["page"]))
            events: list[tuple[int, int]] = []

            with patch.dict(sys.modules, mocks):
                convert_pdf_to_markdown(
                    str(input_pdf),
                    str(workspace),
                    progress_callback=lambda p, t: events.append((p, t)),
                )

        self.assertEqual(events, [(0, 1), (1, 1)])

    def test_convert_missing_input_raises_value_error(self) -> None:
        with TemporaryDirectory() as temp_dir:
            with self.assertRaisesRegex(ValueError, "không tồn tại"):
                convert_pdf_to_markdown("/nonexistent/path.pdf", temp_dir)

    def test_convert_missing_output_dir_raises_value_error(self) -> None:
        with TemporaryDirectory() as temp_dir:
            input_pdf = Path(temp_dir) / "sample.pdf"
            input_pdf.write_bytes(build_text_pdf(["page"]))

            with self.assertRaisesRegex(ValueError, "không tồn tại"):
                convert_pdf_to_markdown(str(input_pdf), "/nonexistent/dir")

    def test_convert_marker_not_installed_raises_runtime_error(self) -> None:
        with TemporaryDirectory() as temp_dir:
            workspace = Path(temp_dir)
            input_pdf = workspace / "sample.pdf"
            input_pdf.write_bytes(build_text_pdf(["page"]))

            broken_modules = {
                "marker.converters.pdf": None,
                "marker.output": None,
                "marker.models": None,
            }
            with patch.dict(sys.modules, broken_modules):
                with self.assertRaises(RuntimeError):
                    convert_pdf_to_markdown(str(input_pdf), str(workspace))

    def test_convert_avoids_overwriting_existing_output(self) -> None:
        mocks = _make_marker_mocks("new content")
        with TemporaryDirectory() as temp_dir:
            workspace = Path(temp_dir)
            input_pdf = workspace / "sample.pdf"
            input_pdf.write_bytes(build_text_pdf(["page"]))
            (workspace / "sample.md").write_text("existing", encoding="utf-8")

            with patch.dict(sys.modules, mocks):
                output_path = Path(convert_pdf_to_markdown(str(input_pdf), str(workspace)))

        self.assertEqual(output_path.name, "sample_1.md")


class ExtractPdfPageRangeTests(unittest.TestCase):
    def test_extract_pdf_page_range_writes_selected_pages(self) -> None:
        with TemporaryDirectory() as temp_dir:
            workspace = Path(temp_dir)
            input_pdf = workspace / "source.pdf"
            input_pdf.write_bytes(build_text_pdf(["Page 1", "Page 2", "Page 3"]))

            output_path = Path(extract_pdf_page_range(str(input_pdf), 2, 3, str(workspace)))
            reader = PdfReader(str(output_path))

            self.assertEqual(len(reader.pages), 2)
            self.assertIn("Page 2", reader.pages[0].extract_text() or "")
            self.assertIn("Page 3", reader.pages[1].extract_text() or "")

    def test_extract_pdf_page_range_validates_bounds(self) -> None:
        with TemporaryDirectory() as temp_dir:
            workspace = Path(temp_dir)
            input_pdf = workspace / "source.pdf"
            input_pdf.write_bytes(build_text_pdf(["Page 1", "Page 2"]))

            with self.assertRaisesRegex(ValueError, "chỉ có 2 trang"):
                extract_pdf_page_range(str(input_pdf), 1, 3, str(workspace))


class ResolvePdfOutputPathTests(unittest.TestCase):
    def test_resolve_markdown_output_path_avoids_overwrite(self) -> None:
        with TemporaryDirectory() as temp_dir:
            output_dir = Path(temp_dir)
            input_pdf = output_dir / "sample.pdf"
            input_pdf.write_bytes(build_text_pdf(["Hello world"]))
            (output_dir / "sample.md").write_text("existing", encoding="utf-8")

            resolved_path = resolve_markdown_output_path(str(output_dir), str(input_pdf))

            self.assertEqual(resolved_path, output_dir / "sample_1.md")


if __name__ == "__main__":
    unittest.main()
```

---

**Step 2: Run the tests — confirm they fail**

```bash
cd "D:/NGUYEN QUANG THANG/polimarket-bet-fixed"
python -m pytest tests/utils/test_pdf_tools.py -v
```

Expected: Multiple ERRORS or FAILURES. Tests that import removed symbols (`normalize_extracted_text`, etc.) will error with `ImportError`. Tests checking the new `convert_pdf_to_markdown` signature will fail with `TypeError`. That's correct — proceed.

---

**Step 3: Commit the failing tests**

```bash
git add tests/utils/test_pdf_tools.py
git commit -m "test: write marker-pdf tests (failing — TDD red phase)"
```

---

## ✅ Task 3: Rewrite `pdf_tools.py`

**Files:**
- Rewrite: `src/utils/pdf_tools.py`

---

**Step 1: Replace the entire file**

Overwrite `src/utils/pdf_tools.py` with:

```python
from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Callable

from pypdf import PdfWriter, PdfReader

ProgressCallback = Callable[[int, int], None]

# ---------------------------------------------------------------------------
# Marker model singleton — loaded once per process
# ---------------------------------------------------------------------------

_marker_models: dict | None = None


def _get_marker_model_dir() -> Path:
    raw = os.environ.get("MARKER_MODEL_DIR", "./models")
    return Path(raw).expanduser().resolve()


def configure_marker_env() -> None:
    """Set HF_HOME to the local models directory before any marker import.

    Idempotent — safe to call multiple times.
    Creates the directory if it does not exist.
    Default: ./models (relative to CWD at app startup).

    Must be called before any import of marker/surya/transformers modules.
    Call at the top of main() before tk.Tk().
    """
    model_dir = _get_marker_model_dir()
    model_dir.mkdir(parents=True, exist_ok=True)
    os.environ["HF_HOME"] = str(model_dir)


def _get_marker_models() -> dict:
    """Load marker models on first call, return cached dict on subsequent calls.

    create_model_dict() takes 30-120s on first run (downloads ~GB of models).
    The singleton ensures users pay this cost only once per process.
    All marker imports are lazy so HF_HOME is guaranteed to be set first.
    """
    global _marker_models
    if _marker_models is None:
        try:
            from marker.models import create_model_dict  # noqa: PLC0415
        except ImportError as error:
            raise RuntimeError(
                "Không thể tải marker. Hãy cài đặt: pip install marker-pdf"
            ) from error
        _marker_models = create_model_dict()
    return _marker_models


# ---------------------------------------------------------------------------
# PDF page range extraction (unchanged)
# ---------------------------------------------------------------------------


def resolve_pdf_range_output_path(output_dir: str, input_pdf: str, start_page: int, end_page: int) -> Path:
    input_path = Path(input_pdf)
    output_directory = Path(output_dir).expanduser().resolve()
    base_name = f"{input_path.stem}_pages_{start_page}_{end_page}"
    candidate = output_directory / f"{base_name}.pdf"
    counter = 1

    while candidate.exists():
        candidate = output_directory / f"{base_name}_{counter}.pdf"
        counter += 1

    return candidate


def extract_pdf_page_range(input_pdf: str, start_page: int, end_page: int, output_dir: str) -> str:
    input_path = Path(input_pdf).expanduser().resolve()
    output_directory = Path(output_dir).expanduser().resolve()

    if not input_path.is_file():
        raise ValueError("File PDF nguồn không tồn tại.")

    if start_page <= 0 or end_page <= 0:
        raise ValueError("Số trang phải lớn hơn 0.")

    if start_page > end_page:
        raise ValueError("Số trang đầu không được lớn hơn số trang cuối.")

    if not output_directory.is_dir():
        raise ValueError("Thư mục lưu không tồn tại.")

    if not os.access(output_directory, os.W_OK):
        raise ValueError("Thư mục lưu không có quyền ghi.")

    reader = PdfReader(str(input_path))
    total_pages = len(reader.pages)

    if end_page > total_pages:
        raise ValueError(f"File PDF chỉ có {total_pages} trang.")

    output_path = resolve_pdf_range_output_path(str(output_directory), str(input_path), start_page, end_page)
    writer = PdfWriter()

    for page_number in range(start_page - 1, end_page):
        writer.add_page(reader.pages[page_number])

    with output_path.open("wb") as output_file:
        writer.write(output_file)

    return str(output_path)


# ---------------------------------------------------------------------------
# Markdown output path resolution
# ---------------------------------------------------------------------------


def resolve_markdown_output_path(output_dir: str, input_pdf: str) -> Path:
    input_path = Path(input_pdf)
    output_directory = Path(output_dir).expanduser().resolve()
    candidate = output_directory / f"{input_path.stem}.md"
    counter = 1

    while candidate.exists():
        candidate = output_directory / f"{input_path.stem}_{counter}.md"
        counter += 1

    return candidate


# ---------------------------------------------------------------------------
# Progress helpers
# ---------------------------------------------------------------------------


def _emit_progress(progress_callback: ProgressCallback | None, processed: int, total: int) -> None:
    if progress_callback is None:
        return
    try:
        progress_callback(processed, total)
    except Exception:
        return


# ---------------------------------------------------------------------------
# PDF → Markdown conversion via marker
# ---------------------------------------------------------------------------


def convert_pdf_to_markdown(
    input_pdf: str,
    output_dir: str,
    progress_callback: ProgressCallback | None = None,
) -> str:
    """Convert a PDF file to Markdown using marker-pdf (GPU-accelerated).

    Progress callback receives exactly two calls: (0, 1) at start and (1, 1) at end.
    Output is written directly from marker — Markdown structure (headings, tables,
    lists) is preserved without further post-processing.

    Raises:
        ValueError: If input_pdf or output_dir is invalid.
        RuntimeError: If marker-pdf is not installed or models cannot be loaded.
    """
    input_path = Path(input_pdf).expanduser().resolve()
    output_directory = Path(output_dir).expanduser().resolve()

    if not input_path.is_file():
        raise ValueError("File PDF nguồn không tồn tại.")

    if not output_directory.is_dir():
        raise ValueError("Thư mục lưu không tồn tại.")

    if not os.access(output_directory, os.W_OK):
        raise ValueError("Thư mục lưu không có quyền ghi.")

    output_path = resolve_markdown_output_path(str(output_directory), str(input_path))

    # Signal start — UI switches progress bar to indeterminate mode
    _emit_progress(progress_callback, 0, 1)

    try:
        from marker.converters.pdf import PdfConverter  # noqa: PLC0415
        from marker.output import text_from_rendered    # noqa: PLC0415
    except ImportError as error:
        raise RuntimeError(
            "Không thể tải marker. Hãy cài đặt: pip install marker-pdf"
        ) from error

    models = _get_marker_models()
    converter = PdfConverter(artifact_dict=models)
    rendered = converter(str(input_path))
    text, _metadata, _images = text_from_rendered(rendered)

    # Write output directly — marker produces well-formed Markdown
    # Steps 5–6 execute unconditionally even when marker returns empty text
    if not text or not text.strip():
        text = ""

    output_path.write_text(text, encoding="utf-8")

    # Signal done — UI stops indeterminate, shows 100%
    _emit_progress(progress_callback, 1, 1)
    return str(output_path)


__all__ = [
    "configure_marker_env",
    "convert_pdf_to_markdown",
    "extract_pdf_page_range",
    "resolve_markdown_output_path",
    "resolve_pdf_range_output_path",
]
```

---

**Step 2: Run the tests — they should all pass now**

```bash
python -m pytest tests/utils/test_pdf_tools.py -v
```

Expected output: all tests PASS. If `test_convert_marker_not_installed` fails, check that `sys.modules` patching with `None` raises `ImportError` on lazy import — Python treats `None` entries in `sys.modules` as "module not found".

---

**Step 3: Commit**

```bash
git add src/utils/pdf_tools.py
git commit -m "feat: replace Tesseract pipeline with marker-pdf GPU engine"
```

---

## ✅ Task 4: Update `pdf_markdown.py` exports

**Files:**
- Rewrite: `small_pdf_helpers/pdf_markdown.py`

---

**Step 1: Replace file**

Overwrite `small_pdf_helpers/pdf_markdown.py` with:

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

---

**Step 2: Verify no import errors**

```bash
python -c "from small_pdf_helpers.pdf_markdown import configure_marker_env, convert_pdf_to_markdown, resolve_markdown_output_path; print('OK')"
```

Expected: `OK`

---

**Step 3: Run full test suite to confirm nothing broken**

```bash
python -m pytest tests/utils/test_pdf_tools.py -v
```

Expected: all PASS.

---

**Step 4: Commit**

```bash
git add small_pdf_helpers/pdf_markdown.py
git commit -m "chore: update pdf_markdown exports for marker-pdf API"
```

---

## ✅ Task 5: Update `main.py` — remove OCR UI, add threading

**Files:**
- Modify: `small_pdf_helpers/main.py`

---

**Step 1: Add missing imports at the top of main.py**

At the top of `small_pdf_helpers/main.py`, the current imports are:

```python
from src.utils.pdf_tools import OCR_MODES, convert_pdf_to_markdown, extract_pdf_page_range
```

Replace with:

```python
import threading

from src.utils.pdf_tools import configure_marker_env, convert_pdf_to_markdown, extract_pdf_page_range
```

---

**Step 2: Update main() to call configure_marker_env first**

Find the `main()` function at the bottom of `main.py`:

```python
def main() -> None:
    root = tk.Tk()
    SmallPdfApp(root)
    root.mainloop()
```

Replace with:

```python
def main() -> None:
    configure_marker_env()
    root = tk.Tk()
    SmallPdfApp(root)
    root.mainloop()
```

---

**Step 3: Replace PdfToMarkdownTab.__init__**

Find `PdfToMarkdownTab.__init__` and replace it with the version that removes `ocr_mode_var`:

```python
def __init__(self, parent: ttk.Notebook) -> None:
    super().__init__(parent, padding=16)
    self.input_pdf_var = tk.StringVar()
    self.output_dir_var = tk.StringVar()
    self.progress_text_var = tk.StringVar(value="")
    self.progress_value_var = tk.DoubleVar(value=0.0)
    self.progress_bar: ttk.Progressbar | None = None
    self.convert_button: ttk.Button | None = None
    self._build_ui()
```

---

**Step 4: Replace PdfToMarkdownTab._build_ui**

Replace the entire `_build_ui` method with:

```python
def _build_ui(self) -> None:
    self.columnconfigure(0, weight=1)

    ttk.Label(self, text="File PDF nguồn").grid(row=0, column=0, sticky="w", pady=(0, 6))
    input_row = ttk.Frame(self)
    input_row.grid(row=1, column=0, sticky="ew", pady=(0, 12))
    input_row.columnconfigure(0, weight=1)
    ttk.Entry(input_row, textvariable=self.input_pdf_var, width=52).grid(row=0, column=0, sticky="ew")
    ttk.Button(input_row, text="Chọn PDF", command=self.choose_input_pdf).grid(row=0, column=1, padx=(8, 0))

    ttk.Label(self, text="Địa chỉ lưu file Markdown").grid(row=2, column=0, sticky="w", pady=(0, 6))
    output_row = ttk.Frame(self)
    output_row.grid(row=3, column=0, sticky="ew", pady=(0, 12))
    output_row.columnconfigure(0, weight=1)
    ttk.Entry(output_row, textvariable=self.output_dir_var, width=52).grid(row=0, column=0, sticky="ew")
    ttk.Button(output_row, text="Chọn thư mục", command=self.choose_output_dir).grid(row=0, column=1, padx=(8, 0))

    ttk.Label(
        self,
        text="Lần đầu chạy sẽ tải models tự động (~vài GB, cần internet).",
    ).grid(row=4, column=0, sticky="w", pady=(0, 16))

    self.progress_bar = ttk.Progressbar(
        self,
        orient="horizontal",
        mode="determinate",
        variable=self.progress_value_var,
        maximum=100,
    )
    self.progress_bar.grid(row=5, column=0, sticky="ew", pady=(0, 6))
    ttk.Label(self, textvariable=self.progress_text_var).grid(row=6, column=0, sticky="w", pady=(0, 10))

    self.convert_button = ttk.Button(self, text="Chuyển sang MD", command=self.convert_pdf)
    self.convert_button.grid(row=7, column=0, sticky="e")
```

---

**Step 5: Replace _on_progress**

Replace the entire `_on_progress` method with:

```python
def _on_progress(self, processed: int, total: int) -> None:
    # Always runs on the main thread (dispatched via self.after() from worker thread,
    # or called directly from convert_pdf for the initial (0,1) signal).
    # Calling configure(indeterminate) + start() on an already-running bar is safe.
    if self.progress_bar is None:
        return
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

---

**Step 6: Replace convert_pdf**

Replace the entire `convert_pdf` method with the threaded version:

```python
def convert_pdf(self) -> None:
    input_pdf = self.input_pdf_var.get().strip()
    output_dir = self.output_dir_var.get().strip()

    if not input_pdf:
        messagebox.showerror("Thiếu dữ liệu", "Vui lòng chọn file PDF nguồn.")
        return

    if not output_dir:
        messagebox.showerror("Thiếu dữ liệu", "Vui lòng chọn thư mục lưu file.")
        return

    self.progress_value_var.set(0.0)
    self.progress_text_var.set("")
    self._set_convert_busy(True)
    # Call directly on main thread for immediate UI feedback.
    # The worker will also dispatch (0,1) via after() — idempotent.
    self._on_progress(0, 1)

    def _run() -> None:
        try:
            output_path = convert_pdf_to_markdown(
                input_pdf,
                output_dir,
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
        if self.progress_bar is not None:
            self.progress_bar.stop()
            self.progress_bar.configure(mode="determinate")
        self.progress_value_var.set(0.0)
        self.progress_text_var.set("")
        messagebox.showerror("Lỗi xử lý", f"Không thể chuyển file PDF sang Markdown.\nChi tiết: {error}")

    threading.Thread(target=_run, daemon=True).start()
```

---

**Step 7: Run tests to confirm nothing regressed**

```bash
python -m pytest tests/utils/test_pdf_tools.py -v
```

Expected: all PASS.

---

**Step 8: Commit**

```bash
git add small_pdf_helpers/main.py
git commit -m "feat: update PDF→MD UI to use marker-pdf with threading"
```

---

## ✅ Task 6: Update uv.lock

**Files:**
- Modified by command: `uv.lock`

---

**Step 1: Check your CUDA version**

```bash
nvidia-smi
```

Note the CUDA version in the top-right corner (e.g., `12.1`, `12.4`, `11.8`).

---

**Step 2: Verify torch CUDA pin in pyproject.toml**

Confirm the `[tool.uv.sources]` section in `pyproject.toml` uses the correct CUDA version from Step 1. Adjust if needed — e.g., for CUDA 12.4, change `cu121` → `cu124` and use the matching torch wheel URL from `https://download.pytorch.org/whl/`.

---

**Step 3: Regenerate lock file**

```bash
cd "D:/NGUYEN QUANG THANG/polimarket-bet-fixed"
uv sync
```

This will:
- Remove `pypdfium2`, `pytesseract`, `opencv-python-headless` from the lock
- Add `marker-pdf` and its transitive deps (torch CUDA, surya, transformers, etc.)

Expected: lock file updates successfully. If torch wheel URL is wrong, uv will report a download error — fix the URL in `pyproject.toml` and retry.

---

**Step 4: Run tests once more to confirm env is still valid**

```bash
python -m pytest tests/utils/test_pdf_tools.py -v
```

---

**Step 5: Commit pyproject.toml and uv.lock together**

```bash
git add pyproject.toml uv.lock
git commit -m "chore: replace pytesseract/pypdfium2/opencv with marker-pdf in lock file"
```

---

## ✅ Task 7: Smoke test the app

No automated tests — manual verification.

**Step 1: Download marker models (first run)**

Ensure you have internet. Run:

```bash
python -c "
from small_pdf_helpers.pdf_markdown import configure_marker_env
configure_marker_env()
from src.utils.pdf_tools import _get_marker_models
print('Loading models...')
_get_marker_models()
print('Models loaded OK')
"
```

Expected: downloads models to `./models/` (~2–5 GB depending on marker version), prints `Models loaded OK`. This takes several minutes on first run.

**Step 2: Launch the app**

```bash
python -m small_pdf_helpers.main
```

Open a test PDF, click "Chuyển sang MD", verify:
- Progress bar goes indeterminate while processing
- Success dialog appears with output path
- Output `.md` file contains headings, tables (if PDF had them), correct Vietnamese text

**Step 3: Final commit (if any last-minute fixes)**

```bash
git add -A
git commit -m "fix: post-smoke-test adjustments"
```

---

## Summary of commits

| # | Message |
|---|---|
| 1 | `chore: set up marker-pdf infrastructure (gitignore, deps, torch CUDA)` |
| 2 | `test: write marker-pdf tests (failing — TDD red phase)` |
| 3 | `feat: replace Tesseract pipeline with marker-pdf GPU engine` |
| 4 | `chore: update pdf_markdown exports for marker-pdf API` |
| 5 | `feat: update PDF→MD UI to use marker-pdf with threading` |
| 6 | `chore: replace pytesseract/pypdfium2/opencv with marker-pdf in lock file` |
