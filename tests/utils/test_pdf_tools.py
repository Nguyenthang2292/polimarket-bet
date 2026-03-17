from __future__ import annotations

from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from pypdf import PdfReader

from src.utils.pdf_tools import (
    _postprocess_ocr_text,
    _select_best_ocr_text,
    convert_pdf_to_markdown,
    extract_pdf_page_range,
    page_needs_ocr,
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


class _FakeOutput:
    DICT = "dict"


class _FakePytesseract:
    Output = _FakeOutput

    def image_to_string(self, image: str, *, lang: str, config: str) -> str:
        if image == "binary" and "--psm 11" in config:
            return "best OCR text with meaningful words and stable structure"
        if "--psm 4" in config:
            return "mid tier ocr text"
        return "noisy @@@ text"

    def image_to_data(self, image: str, *, lang: str, config: str, output_type: str) -> dict[str, list[str]]:
        if image == "binary" and "--psm 11" in config:
            return {"conf": ["92", "90", "93"], "text": ["best", "OCR", "text"]}
        if "--psm 4" in config:
            return {"conf": ["68", "70"], "text": ["mid", "tier"]}
        return {"conf": ["35", "20"], "text": ["@@@", "###"]}


class _FallbackPytesseract:
    Output = _FakeOutput

    def image_to_string(self, image: str, *, lang: str, config: str) -> str:
        return "fallback content from image_to_string"

    def image_to_data(self, image: str, *, lang: str, config: str, output_type: str) -> dict[str, list[str]]:
        raise RuntimeError("image_to_data failed")


class PdfToolsTests(unittest.TestCase):
    def test_resolve_markdown_output_path_avoids_overwrite(self) -> None:
        with TemporaryDirectory() as temp_dir:
            output_dir = Path(temp_dir)
            input_pdf = output_dir / "sample.pdf"
            input_pdf.write_bytes(build_text_pdf(["Hello world"]))
            (output_dir / "sample.md").write_text("existing", encoding="utf-8")

            resolved_path = resolve_markdown_output_path(str(output_dir), str(input_pdf))

            self.assertEqual(resolved_path, output_dir / "sample_1.md")

    def test_convert_pdf_to_markdown_from_text_layer(self) -> None:
        with TemporaryDirectory() as temp_dir:
            workspace = Path(temp_dir)
            input_pdf = workspace / "sample.pdf"
            input_pdf.write_bytes(build_text_pdf(["Hello Page 1", "Hello Page 2"]))

            output_path = Path(convert_pdf_to_markdown(str(input_pdf), str(workspace), enable_ocr=False))
            content = output_path.read_text(encoding="utf-8")

            self.assertEqual(output_path.name, "sample.md")
            self.assertIn("# sample", content)
            self.assertIn("## Trang 1", content)
            self.assertIn("Hello Page 1", content)
            self.assertIn("## Trang 2", content)
            self.assertIn("Hello Page 2", content)
            self.assertNotIn("![", content)

    def test_short_page_text_uses_ocr_fallback(self) -> None:
        with TemporaryDirectory() as temp_dir:
            workspace = Path(temp_dir)
            input_pdf = workspace / "sample.pdf"
            input_pdf.write_bytes(build_text_pdf(["tiny"]))

            with patch("src.utils.pdf_tools.ocr_page_to_text", return_value="OCR recovered content") as mocked_ocr:
                output_path = Path(convert_pdf_to_markdown(str(input_pdf), str(workspace)))

            content = output_path.read_text(encoding="utf-8")
            self.assertEqual(mocked_ocr.call_count, 1)
            self.assertEqual(mocked_ocr.call_args.args[1], 0)
            self.assertIn("OCR recovered content", content)

    def test_noisy_text_layer_still_triggers_ocr(self) -> None:
        with TemporaryDirectory() as temp_dir:
            workspace = Path(temp_dir)
            noisy_page = "@@@ #### $$$ %% ^^ && ** ~~ || /\\ /\\ /\\ /\\ /\\"
            input_pdf = workspace / "noisy.pdf"
            input_pdf.write_bytes(build_text_pdf([noisy_page]))

            with patch("src.utils.pdf_tools.ocr_page_to_text", return_value="Recovered from OCR") as mocked_ocr:
                output_path = Path(convert_pdf_to_markdown(str(input_pdf), str(workspace)))

            content = output_path.read_text(encoding="utf-8")
            self.assertEqual(mocked_ocr.call_count, 1)
            self.assertIn("Recovered from OCR", content)

    def test_convert_pdf_to_markdown_forwards_mode_and_scale(self) -> None:
        with TemporaryDirectory() as temp_dir:
            workspace = Path(temp_dir)
            input_pdf = workspace / "sample.pdf"
            input_pdf.write_bytes(build_text_pdf(["tiny"]))

            with patch("src.utils.pdf_tools.ocr_page_to_text", return_value="OCR recovered") as mocked_ocr:
                convert_pdf_to_markdown(
                    str(input_pdf),
                    str(workspace),
                    ocr_mode="balanced",
                    ocr_render_scale=3.5,
                )

            self.assertEqual(mocked_ocr.call_count, 1)
            self.assertEqual(mocked_ocr.call_args.kwargs["ocr_mode"], "balanced")
            self.assertEqual(mocked_ocr.call_args.kwargs["render_scale"], 3.5)

    def test_convert_pdf_to_markdown_rejects_invalid_mode(self) -> None:
        with TemporaryDirectory() as temp_dir:
            workspace = Path(temp_dir)
            input_pdf = workspace / "sample.pdf"
            input_pdf.write_bytes(build_text_pdf(["tiny"]))

            with self.assertRaisesRegex(ValueError, "Chế độ OCR không hợp lệ"):
                convert_pdf_to_markdown(str(input_pdf), str(workspace), ocr_mode="turbo")

    def test_missing_tesseract_error_is_exposed_clearly(self) -> None:
        with TemporaryDirectory() as temp_dir:
            workspace = Path(temp_dir)
            input_pdf = workspace / "scan.pdf"
            input_pdf.write_bytes(build_text_pdf(["tiny"]))

            with patch(
                "src.utils.pdf_tools.ocr_page_to_text",
                side_effect=RuntimeError(
                    "Không tìm thấy Tesseract. Hãy cài Tesseract và language data 'vie' + 'eng' để xử lý PDF scan."
                ),
            ):
                with self.assertRaisesRegex(RuntimeError, "Không tìm thấy Tesseract"):
                    convert_pdf_to_markdown(str(input_pdf), str(workspace))

    def test_mixed_pdf_uses_text_layer_and_ocr_per_page(self) -> None:
        with TemporaryDirectory() as temp_dir:
            workspace = Path(temp_dir)
            input_pdf = workspace / "mixed.pdf"
            input_pdf.write_bytes(
                build_text_pdf(
                    [
                        "This page already contains enough text to skip OCR and stay in text-layer mode.",
                        "scan",
                    ]
                )
            )

            with patch("src.utils.pdf_tools.ocr_page_to_text", return_value="Recovered from OCR") as mocked_ocr:
                output_path = Path(convert_pdf_to_markdown(str(input_pdf), str(workspace)))

            content = output_path.read_text(encoding="utf-8")
            self.assertEqual(mocked_ocr.call_count, 1)
            self.assertEqual(mocked_ocr.call_args.args[1], 1)
            self.assertIn("This page already contains enough text", content)
            self.assertIn("Recovered from OCR", content)

    def test_page_needs_ocr_threshold_and_quality(self) -> None:
        self.assertTrue(page_needs_ocr("too short"))
        self.assertFalse(page_needs_ocr("x" * 40))
        self.assertTrue(page_needs_ocr("@@@ ### $$$ %%% ^^^ &&& ***"))
        self.assertFalse(page_needs_ocr("This is a valid sentence with enough words and healthy alphanumeric balance."))

    def test_select_best_ocr_pass_uses_highest_scored_candidate(self) -> None:
        best_text = _select_best_ocr_text(
            images={"grayscale": "grayscale", "binary": "binary"},
            pytesseract=_FakePytesseract(),
            lang="vie+eng",
            ocr_mode="accurate",
            tesseract_not_found_error=RuntimeError,
        )

        self.assertIn("best OCR text", best_text)

    def test_select_best_ocr_pass_fallback_when_scoring_fails(self) -> None:
        selected_text = _select_best_ocr_text(
            images={"grayscale": "grayscale", "binary": "binary"},
            pytesseract=_FallbackPytesseract(),
            lang="vie+eng",
            ocr_mode="balanced",
            tesseract_not_found_error=RuntimeError,
        )

        self.assertIn("fallback content", selected_text)

    def test_postprocess_ocr_text_joins_hyphenated_breaks(self) -> None:
        processed = _postprocess_ocr_text("infor-\nmation  line\n\n\nnext")
        self.assertEqual(processed, "information line\n\nnext")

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


if __name__ == "__main__":
    unittest.main()
