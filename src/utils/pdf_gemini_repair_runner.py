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
