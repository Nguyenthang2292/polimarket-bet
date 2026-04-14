from __future__ import annotations

import os
import sys
import types
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import MagicMock, patch

from src.utils.pdf_gemini_repair_runner import repair_with_gemini


class RepairWithGeminiTests(unittest.TestCase):
    def test_skips_without_api_key(self) -> None:
        with patch.dict(os.environ, {}, clear=True):
            repair_with_gemini("input.pdf", Path("out.md"), progress_callback=None)

    def test_emits_skip_message_to_callback(self) -> None:
        messages: list[str] = []
        with patch.dict(os.environ, {}, clear=True):
            repair_with_gemini("input.pdf", Path("out.md"), progress_callback=messages.append)
        self.assertTrue(any("GEMINI_API_KEY" in msg for msg in messages))

    def test_calls_repair_hexagram_tables_when_key_present(self) -> None:
        with TemporaryDirectory() as temp_dir:
            md_path = Path(temp_dir) / "out.md"
            md_path.write_text("test content", encoding="utf-8")

            mock_client_cls = MagicMock()
            mock_repair = MagicMock()

            gemini_module = types.ModuleType("src.utils.gemini_vision_client")
            setattr(gemini_module, "GeminiVisionClient", mock_client_cls)

            repair_module = types.ModuleType("src.utils.pdf_hexagram_repair")
            setattr(repair_module, "repair_hexagram_tables", mock_repair)

            with patch.dict(
                sys.modules,
                {
                    "src.utils.gemini_vision_client": gemini_module,
                    "src.utils.pdf_hexagram_repair": repair_module,
                },
            ):
                with patch.dict(os.environ, {"GEMINI_API_KEY": "fake-key"}):
                    repair_with_gemini("input.pdf", md_path)

        mock_client_cls.assert_called_once_with(api_key="fake-key")
        mock_repair.assert_called_once()
        kwargs = mock_repair.call_args.kwargs
        self.assertEqual(kwargs["md_path"], md_path)
        self.assertEqual(kwargs["pdf_path"], Path("input.pdf"))
        self.assertTrue(callable(kwargs["progress_cb"]))

    def test_swallows_exceptions_silently(self) -> None:
        with TemporaryDirectory() as temp_dir:
            md_path = Path(temp_dir) / "out.md"
            md_path.write_text("content", encoding="utf-8")
            messages: list[str] = []

            gemini_module = types.ModuleType("src.utils.gemini_vision_client")
            setattr(gemini_module, "GeminiVisionClient", MagicMock(side_effect=RuntimeError("boom")))

            repair_module = types.ModuleType("src.utils.pdf_hexagram_repair")
            setattr(repair_module, "repair_hexagram_tables", MagicMock())

            with patch.dict(
                sys.modules,
                {
                    "src.utils.gemini_vision_client": gemini_module,
                    "src.utils.pdf_hexagram_repair": repair_module,
                },
            ):
                with patch.dict(os.environ, {"GEMINI_API_KEY": "fake-key"}):
                    repair_with_gemini("input.pdf", md_path, progress_callback=messages.append)

        self.assertTrue(any("Gemini fix thất bại" in msg for msg in messages))


if __name__ == "__main__":
    unittest.main()
