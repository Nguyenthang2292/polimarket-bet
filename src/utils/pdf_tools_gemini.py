from __future__ import annotations

import os
from pathlib import Path
from typing import Callable

from src.utils.pdf_tools import resolve_markdown_output_path

ProgressCallback = Callable[[int, int], None]


def _emit_progress(
    progress_callback: ProgressCallback | None,
    processed: int,
    total: int,
) -> None:
    if progress_callback is None:
        return
    try:
        progress_callback(processed, total)
    except Exception:
        return


def _render_page(doc: object, page_index: int, dpi: int = 150) -> object:
    """Render một trang PDF thành PIL Image dùng pymupdf."""
    try:
        import fitz  # noqa: PLC0415
        from PIL import Image  # noqa: PLC0415
    except ImportError as error:
        raise RuntimeError(
            "Không thể tải pymupdf. Hãy cài đặt: pip install pymupdf"
        ) from error

    page = doc[page_index]  # type: ignore[index]
    mat = fitz.Matrix(dpi / 72, dpi / 72)
    pix = page.get_pixmap(matrix=mat)
    return Image.frombytes("RGB", [pix.width, pix.height], pix.samples)


def convert_pdf_to_markdown_gemini(
    input_pdf: str,
    output_dir: str,
    progress_callback: ProgressCallback | None = None,
) -> str:
    """Convert PDF to Markdown bằng cách gửi từng trang lên Gemini Vision API.

    Phù hợp với PDF scan (không có text layer).
    Progress callback: (page_processed, total_pages).
    Yêu cầu biến môi trường GEMINI_API_KEY.

    Raises:
        ValueError: Thiếu API key, file/dir không hợp lệ.
        RuntimeError: pymupdf chưa cài, hoặc tất cả trang đều lỗi.
    """
    api_key = os.environ.get("GEMINI_API_KEY", "")
    if not api_key:
        raise ValueError(
            "Thiếu GEMINI_API_KEY. Hãy thêm vào file .env hoặc biến môi trường."
        )

    input_path = Path(input_pdf).expanduser().resolve()
    output_directory = Path(output_dir).expanduser().resolve()

    if not input_path.is_file():
        raise ValueError("File PDF nguồn không tồn tại.")

    if not output_directory.is_dir():
        raise ValueError("Thư mục lưu không tồn tại.")

    if not os.access(output_directory, os.W_OK):
        raise ValueError("Thư mục lưu không có quyền ghi.")

    try:
        import fitz  # noqa: PLC0415
    except ImportError as error:
        raise RuntimeError(
            "Không thể tải pymupdf. Hãy cài đặt: pip install pymupdf"
        ) from error

    from src.utils.gemini_vision_client import GeminiVisionClient  # noqa: PLC0415

    client = GeminiVisionClient(api_key=api_key)
    output_path = resolve_markdown_output_path(str(output_directory), str(input_path))

    doc = fitz.open(str(input_path))
    total_pages = len(doc)

    _emit_progress(progress_callback, 0, total_pages)

    sections: list[str] = []
    error_count = 0

    for page_index in range(total_pages):
        try:
            image = _render_page(doc, page_index)
            text = client.extract_full_page(image)
            sections.append(text)
        except Exception as error:
            sections.append(f"<!-- Gemini error: page {page_index + 1} — {error} -->")
            error_count += 1

        _emit_progress(progress_callback, page_index + 1, total_pages)

    doc.close()

    if error_count == total_pages:
        raise RuntimeError(
            f"Gemini không trích xuất được nội dung từ tất cả {total_pages} trang."
        )

    markdown = "\n\n---\n\n".join(sections)
    output_path.write_text(markdown, encoding="utf-8")

    return str(output_path)


__all__ = ["convert_pdf_to_markdown_gemini"]
