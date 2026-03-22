from __future__ import annotations

import sys
import types
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any
import unittest
from unittest.mock import MagicMock, patch

from pypdf import PdfReader

from src.utils.pdf_tools import (
    _detect_vram_gb,
    _get_marker_config,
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


class DetectVramGbTests(unittest.TestCase):
    def test_no_gpu_returns_zero(self) -> None:
        fake_torch = types.SimpleNamespace(
            cuda=types.SimpleNamespace(
                is_available=MagicMock(return_value=False),
            )
        )
        with patch.dict(sys.modules, {"torch": fake_torch}):
            self.assertEqual(_detect_vram_gb(), 0.0)

    def test_torch_import_error_returns_zero(self) -> None:
        with patch.dict(sys.modules, {"torch": None}):
            self.assertEqual(_detect_vram_gb(), 0.0)

    def test_with_gpu_returns_vram(self) -> None:
        mock_props = types.SimpleNamespace(total_memory=8 * 1024**3)
        fake_torch = types.SimpleNamespace(
            cuda=types.SimpleNamespace(
                is_available=MagicMock(return_value=True),
                get_device_properties=MagicMock(return_value=mock_props),
            )
        )

        with patch.dict(sys.modules, {"torch": fake_torch}):
            self.assertAlmostEqual(_detect_vram_gb(), 8.0, places=2)


class GetMarkerConfigTests(unittest.TestCase):
    def test_thresholds(self) -> None:
        cases = [
            (0.0, 1, 2),   # CPU only
            (4.0, 1, 2),   # < 6 GB
            (6.0, 2, 4),   # exactly 6 GB
            (8.0, 2, 4),   # 6-12 GB
            (12.0, 4, 4),  # exactly 12 GB
            (16.0, 4, 4),  # > 12 GB
        ]

        for vram_gb, expected_multiplier, expected_workers in cases:
            with self.subTest(vram_gb=vram_gb):
                config = _get_marker_config(vram_gb)
                self.assertEqual(config["batch_multiplier"], expected_multiplier)
                self.assertEqual(config["workers"], expected_workers)


if __name__ == "__main__":
    unittest.main()
