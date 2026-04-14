from __future__ import annotations

from collections.abc import Sequence
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, patch

from pypdf import PdfWriter

from src.utils.pdf_tools_unstructured import convert_pdf_to_markdown


def _write_sample_pdf(path: Path) -> None:
    writer = PdfWriter()
    writer.add_blank_page(width=612, height=792)
    with path.open("wb") as file_obj:
        writer.write(file_obj)


def _make_unstructured_mocks(
    *,
    partition_result: list[object] | None = None,
    chunk_result: Sequence[object] | None = None,
    partition_side_effect: Exception | None = None,
) -> dict[str, object]:
    partition_pdf_mod = MagicMock()
    if partition_side_effect is not None:
        partition_pdf_mod.partition_pdf.side_effect = partition_side_effect
    else:
        partition_pdf_mod.partition_pdf.return_value = partition_result or []

    chunk_title_mod = MagicMock()
    chunk_title_mod.chunk_by_title.return_value = list(chunk_result) if chunk_result is not None else []

    return {
        "unstructured": MagicMock(),
        "unstructured.partition": MagicMock(),
        "unstructured.partition.pdf": partition_pdf_mod,
        "unstructured.chunking": MagicMock(),
        "unstructured.chunking.title": chunk_title_mod,
    }


class ConvertPdfToMarkdownUnstructuredTests(unittest.TestCase):
    def test_convert_pdf_basic(self) -> None:
        chunks = [SimpleNamespace(text="## Title\n\nBody")]
        mocks = _make_unstructured_mocks(partition_result=[SimpleNamespace(text="x")], chunk_result=chunks)

        with TemporaryDirectory() as temp_dir:
            workspace = Path(temp_dir)
            input_pdf = workspace / "sample.pdf"
            _write_sample_pdf(input_pdf)

            with patch.dict(sys.modules, mocks):
                output_path = Path(convert_pdf_to_markdown(str(input_pdf), str(workspace)))

            self.assertTrue(output_path.exists())
            self.assertIn("Title", output_path.read_text(encoding="utf-8"))

    def test_convert_pdf_sections_separated(self) -> None:
        chunks = [
            SimpleNamespace(text="# Section 1\n\nA"),
            SimpleNamespace(text="# Section 2\n\nB"),
        ]
        mocks = _make_unstructured_mocks(partition_result=[SimpleNamespace(text="x")], chunk_result=chunks)

        with TemporaryDirectory() as temp_dir:
            workspace = Path(temp_dir)
            input_pdf = workspace / "sample.pdf"
            _write_sample_pdf(input_pdf)

            with patch.dict(sys.modules, mocks):
                output_path = Path(convert_pdf_to_markdown(str(input_pdf), str(workspace)))

            content = output_path.read_text(encoding="utf-8")
            self.assertIn("---", content)
            self.assertIn("Section 1", content)
            self.assertIn("Section 2", content)

    def test_convert_pdf_empty_raises(self) -> None:
        chunks = [SimpleNamespace(text="   ")]
        mocks = _make_unstructured_mocks(partition_result=[SimpleNamespace(text="x")], chunk_result=chunks)

        with TemporaryDirectory() as temp_dir:
            workspace = Path(temp_dir)
            input_pdf = workspace / "sample.pdf"
            _write_sample_pdf(input_pdf)

            with patch.dict(sys.modules, mocks):
                with self.assertRaisesRegex(ValueError, "Không trích xuất được nội dung"):
                    convert_pdf_to_markdown(str(input_pdf), str(workspace))

    def test_convert_bad_file_raises_runtime_error(self) -> None:
        mocks = _make_unstructured_mocks(partition_side_effect=Exception("parse failed"))

        with TemporaryDirectory() as temp_dir:
            workspace = Path(temp_dir)
            input_pdf = workspace / "not_really_pdf.pdf"
            input_pdf.write_text("not a pdf", encoding="utf-8")

            with patch.dict(sys.modules, mocks):
                with self.assertRaisesRegex(RuntimeError, "Unstructured failed to parse PDF"):
                    convert_pdf_to_markdown(str(input_pdf), str(workspace))


if __name__ == "__main__":
    unittest.main()

