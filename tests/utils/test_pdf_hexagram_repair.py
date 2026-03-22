from __future__ import annotations

from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from src.utils.pdf_hexagram_repair import (
    NO_HEXAGRAM_TABLE,
    detect_pages_to_repair,
    insert_fail_comment,
    repair_hexagram_tables,
    replace_page_block,
)


class _FakeImage:
    def __init__(self, label: str) -> None:
        self.label = label


class _FakeClient:
    def __init__(self, responses: list[str | Exception]) -> None:
        self.responses = responses
        self.calls: list[str] = []

    def extract_hexagram_table(self, image: object) -> str:
        self.calls.append(getattr(image, "label", "unknown"))
        response = self.responses[len(self.calls) - 1]
        if isinstance(response, Exception):
            raise response
        return response


class DetectPagesTests(unittest.TestCase):
    def test_detect_pages_from_image_refs_and_broken_table(self) -> None:
        md_text = (
            "Intro\n\n"
            "![a](_page_0_Picture_1.png)\n"
            "| A | **** |\n\n"
            "![b](_page_1_Picture_1.png)\n"
            "| B | ok |\n"
            "| C | **** |\n"
        )

        self.assertEqual(detect_pages_to_repair(md_text), {0, 1})


class ReplacePageBlockTests(unittest.TestCase):
    def test_replace_page_block_replaces_only_target_page(self) -> None:
        md_text = (
            "# Title\n\n"
            "![a](_page_0_Picture_1.png)\n"
            "| broken **** |\n\n"
            "![b](_page_1_Picture_1.png)\n"
            "| keep |\n"
        )

        updated = replace_page_block(md_text, 0, "## Fixed page 1")

        self.assertIn("## Fixed page 1", updated)
        self.assertNotIn("broken ****", updated)
        self.assertIn("![b](_page_1_Picture_1.png)", updated)

    def test_replace_page_block_skips_no_hexagram_marker(self) -> None:
        md_text = "![a](_page_0_Picture_1.png)\n| broken **** |\n"

        self.assertEqual(replace_page_block(md_text, 0, NO_HEXAGRAM_TABLE), md_text)


class RepairHexagramTablesTests(unittest.TestCase):
    def test_repair_hexagram_tables_skips_no_table_and_keeps_other_pages(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            md_path = root / "sample.md"
            pdf_path = root / "sample.pdf"
            md_path.write_text(
                "# Title\n\n"
                "![a](_page_0_Picture_1.png)\n"
                "| broken **** |\n\n"
                "![b](_page_1_Picture_1.png)\n"
                "| broken **** table 2 |\n",
                encoding="utf-8",
            )
            pdf_path.write_bytes(b"%PDF-1.4\n")

            # page-1 → fixed content, page-2 → NO_HEXAGRAM_TABLE (kept as-is)
            client = _FakeClient(["## Fixed page 1", NO_HEXAGRAM_TABLE])

            with patch(
                "src.utils.pdf_hexagram_repair.convert_from_path",
                return_value=[_FakeImage("page-1"), _FakeImage("page-2")],
            ):
                repair_hexagram_tables(md_path, pdf_path, client)

            result = md_path.read_text(encoding="utf-8")
            self.assertIn("## Fixed page 1", result)
            self.assertIn("![b](_page_1_Picture_1.png)", result)
            # Page 2 keeps original broken content because Gemini returned NO_HEXAGRAM_TABLE
            self.assertIn("broken **** table 2", result)
            self.assertEqual(client.calls, ["page-1", "page-2"])

    def test_repair_hexagram_tables_inserts_fail_comment_on_exception(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            md_path = root / "sample.md"
            pdf_path = root / "sample.pdf"
            md_path.write_text(
                "![a](_page_0_Picture_1.png)\n"
                "| broken **** |\n",
                encoding="utf-8",
            )
            pdf_path.write_bytes(b"%PDF-1.4\n")

            client = _FakeClient([RuntimeError("boom")])

            with patch(
                "src.utils.pdf_hexagram_repair.convert_from_path",
                return_value=[_FakeImage("page-1")],
            ):
                repair_hexagram_tables(md_path, pdf_path, client)

            result = md_path.read_text(encoding="utf-8")
            self.assertIn("<!-- GEMINI_FIX_FAILED: page 1 -->", result)
            self.assertIn("| broken **** |", result)

    def test_insert_fail_comment_uses_one_indexed_page_number(self) -> None:
        md_text = "![a](_page_0_Picture_1.png)\n| broken **** |\n"

        self.assertIn("page 1", insert_fail_comment(md_text, 0, 1))


if __name__ == "__main__":
    unittest.main()
