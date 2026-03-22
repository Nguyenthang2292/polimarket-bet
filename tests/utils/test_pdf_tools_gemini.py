from __future__ import annotations

import os
import sys
import types
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import MagicMock, patch

from src.utils.pdf_tools_gemini import convert_pdf_to_markdown_gemini


class _FakeDoc:
    def __init__(self, total_pages: int) -> None:
        self._pages = [object() for _ in range(total_pages)]
        self.closed = False

    def __len__(self) -> int:
        return len(self._pages)

    def __getitem__(self, index: int) -> object:
        return self._pages[index]

    def close(self) -> None:
        self.closed = True


class PdfToolsGeminiTests(unittest.TestCase):
    def test_missing_api_key_raises_value_error(self) -> None:
        with patch.dict(os.environ, {}, clear=True):
            with self.assertRaisesRegex(ValueError, "GEMINI_API_KEY"):
                convert_pdf_to_markdown_gemini("input.pdf", "output")

    def test_missing_input_pdf_raises_value_error(self) -> None:
        with TemporaryDirectory() as temp_dir:
            with patch.dict(os.environ, {"GEMINI_API_KEY": "fake-key"}):
                with self.assertRaisesRegex(ValueError, "không tồn tại"):
                    convert_pdf_to_markdown_gemini("missing.pdf", temp_dir)

    def test_missing_output_dir_raises_value_error(self) -> None:
        with TemporaryDirectory() as temp_dir:
            input_pdf = Path(temp_dir) / "sample.pdf"
            input_pdf.write_bytes(b"%PDF-1.4\n")

            with patch.dict(os.environ, {"GEMINI_API_KEY": "fake-key"}):
                with self.assertRaisesRegex(ValueError, "không tồn tại"):
                    convert_pdf_to_markdown_gemini(str(input_pdf), str(Path(temp_dir) / "missing"))

    def test_convert_calls_extract_per_page(self) -> None:
        with TemporaryDirectory() as temp_dir:
            workspace = Path(temp_dir)
            input_pdf = workspace / "sample.pdf"
            input_pdf.write_bytes(b"%PDF-1.4\n")

            fake_doc = _FakeDoc(total_pages=3)
            fake_client = MagicMock()
            fake_client.extract_full_page.side_effect = ["p1", "p2", "p3"]
            fake_fitz = types.SimpleNamespace(open=MagicMock(return_value=fake_doc))

            with patch.dict(os.environ, {"GEMINI_API_KEY": "fake-key"}):
                with patch.dict(sys.modules, {"fitz": fake_fitz}):
                    with patch("src.utils.gemini_vision_client.GeminiVisionClient", return_value=fake_client):
                        with patch("src.utils.pdf_tools_gemini._render_page", return_value=object()):
                            convert_pdf_to_markdown_gemini(str(input_pdf), str(workspace))

            self.assertEqual(fake_client.extract_full_page.call_count, 3)
            self.assertTrue(fake_doc.closed)

    def test_progress_emits_correct_sequence(self) -> None:
        with TemporaryDirectory() as temp_dir:
            workspace = Path(temp_dir)
            input_pdf = workspace / "sample.pdf"
            input_pdf.write_bytes(b"%PDF-1.4\n")
            events: list[tuple[int, int]] = []

            fake_doc = _FakeDoc(total_pages=3)
            fake_client = MagicMock()
            fake_client.extract_full_page.side_effect = ["p1", "p2", "p3"]
            fake_fitz = types.SimpleNamespace(open=MagicMock(return_value=fake_doc))

            with patch.dict(os.environ, {"GEMINI_API_KEY": "fake-key"}):
                with patch.dict(sys.modules, {"fitz": fake_fitz}):
                    with patch("src.utils.gemini_vision_client.GeminiVisionClient", return_value=fake_client):
                        with patch("src.utils.pdf_tools_gemini._render_page", return_value=object()):
                            convert_pdf_to_markdown_gemini(
                                str(input_pdf),
                                str(workspace),
                                progress_callback=lambda p, t: events.append((p, t)),
                            )

            self.assertEqual(events, [(0, 3), (1, 3), (2, 3), (3, 3)])

    def test_single_page_error_inserts_comment(self) -> None:
        with TemporaryDirectory() as temp_dir:
            workspace = Path(temp_dir)
            input_pdf = workspace / "sample.pdf"
            input_pdf.write_bytes(b"%PDF-1.4\n")

            fake_doc = _FakeDoc(total_pages=2)
            fake_client = MagicMock()
            fake_client.extract_full_page.side_effect = [RuntimeError("boom"), "ok page"]
            fake_fitz = types.SimpleNamespace(open=MagicMock(return_value=fake_doc))

            with patch.dict(os.environ, {"GEMINI_API_KEY": "fake-key"}):
                with patch.dict(sys.modules, {"fitz": fake_fitz}):
                    with patch("src.utils.gemini_vision_client.GeminiVisionClient", return_value=fake_client):
                        with patch("src.utils.pdf_tools_gemini._render_page", return_value=object()):
                            output_path = Path(convert_pdf_to_markdown_gemini(str(input_pdf), str(workspace)))

            content = output_path.read_text(encoding="utf-8")
            self.assertIn("<!-- Gemini error: page 1", content)
            self.assertIn("ok page", content)

    def test_all_pages_error_raises_runtime_error(self) -> None:
        with TemporaryDirectory() as temp_dir:
            workspace = Path(temp_dir)
            input_pdf = workspace / "sample.pdf"
            input_pdf.write_bytes(b"%PDF-1.4\n")

            fake_doc = _FakeDoc(total_pages=2)
            fake_client = MagicMock()
            fake_client.extract_full_page.side_effect = [RuntimeError("boom-1"), RuntimeError("boom-2")]
            fake_fitz = types.SimpleNamespace(open=MagicMock(return_value=fake_doc))

            with patch.dict(os.environ, {"GEMINI_API_KEY": "fake-key"}):
                with patch.dict(sys.modules, {"fitz": fake_fitz}):
                    with patch("src.utils.gemini_vision_client.GeminiVisionClient", return_value=fake_client):
                        with patch("src.utils.pdf_tools_gemini._render_page", return_value=object()):
                            with self.assertRaisesRegex(RuntimeError, "tất cả 2 trang"):
                                convert_pdf_to_markdown_gemini(str(input_pdf), str(workspace))

    def test_output_pages_joined_with_separator(self) -> None:
        with TemporaryDirectory() as temp_dir:
            workspace = Path(temp_dir)
            input_pdf = workspace / "sample.pdf"
            input_pdf.write_bytes(b"%PDF-1.4\n")

            fake_doc = _FakeDoc(total_pages=3)
            fake_client = MagicMock()
            fake_client.extract_full_page.side_effect = ["alpha", "beta", "gamma"]
            fake_fitz = types.SimpleNamespace(open=MagicMock(return_value=fake_doc))

            with patch.dict(os.environ, {"GEMINI_API_KEY": "fake-key"}):
                with patch.dict(sys.modules, {"fitz": fake_fitz}):
                    with patch("src.utils.gemini_vision_client.GeminiVisionClient", return_value=fake_client):
                        with patch("src.utils.pdf_tools_gemini._render_page", return_value=object()):
                            output_path = Path(convert_pdf_to_markdown_gemini(str(input_pdf), str(workspace)))

            content = output_path.read_text(encoding="utf-8")
            self.assertEqual(content, "alpha\n\n---\n\nbeta\n\n---\n\ngamma")

    def test_avoids_overwriting_existing_output(self) -> None:
        with TemporaryDirectory() as temp_dir:
            workspace = Path(temp_dir)
            input_pdf = workspace / "sample.pdf"
            input_pdf.write_bytes(b"%PDF-1.4\n")
            (workspace / "sample.md").write_text("existing", encoding="utf-8")

            fake_doc = _FakeDoc(total_pages=1)
            fake_client = MagicMock()
            fake_client.extract_full_page.return_value = "new content"
            fake_fitz = types.SimpleNamespace(open=MagicMock(return_value=fake_doc))

            with patch.dict(os.environ, {"GEMINI_API_KEY": "fake-key"}):
                with patch.dict(sys.modules, {"fitz": fake_fitz}):
                    with patch("src.utils.gemini_vision_client.GeminiVisionClient", return_value=fake_client):
                        with patch("src.utils.pdf_tools_gemini._render_page", return_value=object()):
                            output_path = Path(convert_pdf_to_markdown_gemini(str(input_pdf), str(workspace)))

            self.assertEqual(output_path.name, "sample_1.md")


if __name__ == "__main__":
    unittest.main()
