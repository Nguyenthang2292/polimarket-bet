from __future__ import annotations

import os
import re
import shutil
import unicodedata
from pathlib import Path
from typing import Any, Literal

from pypdf import PdfReader, PdfWriter

OCRMode = Literal["fast", "balanced", "accurate"]
OCR_MIN_NON_WHITESPACE_CHARACTERS = 40
OCR_TEXT_LAYER_QUALITY_THRESHOLD = 0.58
OCR_DEFAULT_MODE: OCRMode = "accurate"
OCR_MODES: tuple[OCRMode, ...] = ("fast", "balanced", "accurate")
OCR_RENDER_SCALES: dict[OCRMode, float] = {
    "fast": 2.0,
    "balanced": 3.0,
    "accurate": 4.0,
}
OCR_PASS_CONFIGS: dict[OCRMode, tuple[tuple[str, str], ...]] = {
    "fast": (("--oem 1 --psm 6", "grayscale"),),
    "balanced": (
        ("--oem 1 --psm 6", "grayscale"),
        ("--oem 1 --psm 6", "binary"),
        ("--oem 1 --psm 4", "grayscale"),
    ),
    "accurate": (
        ("--oem 1 --psm 6", "grayscale"),
        ("--oem 1 --psm 6", "binary"),
        ("--oem 1 --psm 4", "grayscale"),
        ("--oem 1 --psm 4", "binary"),
        ("--oem 1 --psm 11", "grayscale"),
        ("--oem 1 --psm 11", "binary"),
    ),
}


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


def resolve_markdown_output_path(output_dir: str, input_pdf: str) -> Path:
    input_path = Path(input_pdf)
    output_directory = Path(output_dir).expanduser().resolve()
    candidate = output_directory / f"{input_path.stem}.md"
    counter = 1

    while candidate.exists():
        candidate = output_directory / f"{input_path.stem}_{counter}.md"
        counter += 1

    return candidate


def normalize_extracted_text(text: str) -> str:
    normalized_text = text.replace("\r\n", "\n").replace("\r", "\n").replace("\xa0", " ")
    lines: list[str] = []
    previous_blank = False

    for raw_line in normalized_text.split("\n"):
        line = re.sub(r"[ \t]+", " ", raw_line).strip()
        if not line:
            if lines and not previous_blank:
                lines.append("")
            previous_blank = True
            continue

        lines.append(line)
        previous_blank = False

    while lines and not lines[-1]:
        lines.pop()

    return "\n".join(lines)


def _token_is_anomalous(token: str) -> bool:
    if len(token) <= 2:
        return False

    symbol_count = sum(1 for character in token if not character.isalnum())
    if symbol_count / len(token) > 0.5:
        return True

    if re.search(r"(.)\1{3,}", token):
        return True

    if len(token) >= 8 and not re.search(r"[AEIOUYaeiouyÀ-ỹà-ỹ]", token):
        return True

    return False


def _text_quality_score(text: str, minimum_characters: int = OCR_MIN_NON_WHITESPACE_CHARACTERS) -> float:
    non_whitespace_characters = [character for character in text if not character.isspace()]
    non_whitespace_count = len(non_whitespace_characters)
    if non_whitespace_count == 0:
        return 0.0

    alphanumeric_count = sum(1 for character in non_whitespace_characters if character.isalnum())
    alphanumeric_ratio = alphanumeric_count / non_whitespace_count

    garbage_count = sum(
        1
        for character in non_whitespace_characters
        if not character.isalnum() and character not in ".,;:!?()[]{}<>/\\'\"`~@#$%^&*_=+-|"
    )
    garbage_ratio = garbage_count / non_whitespace_count

    tokens = re.findall(r"\S+", text)
    anomalous_count = sum(1 for token in tokens if _token_is_anomalous(token))
    anomalous_ratio = anomalous_count / max(1, len(tokens))

    character_score = min(1.0, non_whitespace_count / max(1, minimum_characters))
    score = (
        (0.35 * character_score)
        + (0.35 * alphanumeric_ratio)
        + (0.20 * (1 - garbage_ratio))
        + (0.10 * (1 - anomalous_ratio))
    )
    return max(0.0, min(1.0, score))


def page_needs_ocr(text: str, minimum_characters: int = OCR_MIN_NON_WHITESPACE_CHARACTERS) -> bool:
    return _text_quality_score(text, minimum_characters) < OCR_TEXT_LAYER_QUALITY_THRESHOLD


def _close_safely(resource: Any) -> None:
    close_method = getattr(resource, "close", None)
    if callable(close_method):
        close_method()


def _configure_pytesseract(pytesseract: Any) -> None:
    if getattr(pytesseract.pytesseract, "tesseract_cmd", None):
        configured = Path(str(pytesseract.pytesseract.tesseract_cmd))
        if configured.is_file():
            return

    detected = shutil.which("tesseract")
    if detected:
        pytesseract.pytesseract.tesseract_cmd = detected
    else:
        candidates = [
            Path("C:/Program Files/Tesseract-OCR/tesseract.exe"),
            Path("C:/Program Files (x86)/Tesseract-OCR/tesseract.exe"),
        ]
        local_app_data = os.environ.get("LOCALAPPDATA")
        if local_app_data:
            candidates.append(Path(local_app_data) / "Programs" / "Tesseract-OCR" / "tesseract.exe")

        for candidate in candidates:
            if candidate.is_file():
                pytesseract.pytesseract.tesseract_cmd = str(candidate)
                break

    if not os.environ.get("TESSDATA_PREFIX"):
        local_app_data = os.environ.get("LOCALAPPDATA")
        if local_app_data:
            user_tessdata = Path(local_app_data) / "Tesseract-OCR" / "tessdata"
            if user_tessdata.is_dir():
                os.environ["TESSDATA_PREFIX"] = str(user_tessdata)


def _load_ocr_dependencies() -> tuple[Any, Any, type[Exception], Any, Any]:
    try:
        import pypdfium2 as pdfium
    except ImportError as error:
        raise RuntimeError(
            "Không thể chạy OCR vì thiếu thư viện pypdfium2. Hãy cài lại dependencies của ứng dụng."
        ) from error

    try:
        import pytesseract
        from pytesseract import TesseractNotFoundError
    except ImportError as error:
        raise RuntimeError(
            "Không thể chạy OCR vì thiếu thư viện pytesseract. Hãy cài lại dependencies của ứng dụng."
        ) from error

    _configure_pytesseract(pytesseract)

    try:
        import cv2
    except ImportError as error:
        raise RuntimeError(
            "Không thể chạy OCR vì thiếu thư viện OpenCV. Hãy cài opencv-python-headless để xử lý PDF scan."
        ) from error

    try:
        import numpy as np
    except ImportError as error:
        raise RuntimeError("Không thể chạy OCR vì thiếu numpy (dependency của OpenCV).") from error

    return pdfium, pytesseract, TesseractNotFoundError, cv2, np


def _resolve_render_scale(ocr_mode: OCRMode, explicit_scale: float | None) -> float:
    if explicit_scale is not None:
        if explicit_scale <= 0:
            raise ValueError("Giá trị ocr_render_scale phải lớn hơn 0.")
        return explicit_scale
    return OCR_RENDER_SCALES[ocr_mode]


def _rotate_image(image: Any, degrees: int, cv2: Any) -> Any:
    normalized_degrees = degrees % 360
    if normalized_degrees == 0:
        return image
    if normalized_degrees == 90:
        return cv2.rotate(image, cv2.ROTATE_90_CLOCKWISE)
    if normalized_degrees == 180:
        return cv2.rotate(image, cv2.ROTATE_180)
    if normalized_degrees == 270:
        return cv2.rotate(image, cv2.ROTATE_90_COUNTERCLOCKWISE)

    height, width = image.shape[:2]
    matrix = cv2.getRotationMatrix2D((width / 2, height / 2), normalized_degrees, 1.0)
    return cv2.warpAffine(
        image,
        matrix,
        (width, height),
        flags=cv2.INTER_CUBIC,
        borderMode=cv2.BORDER_REPLICATE,
    )


def _deskew_image(grayscale: Any, cv2: Any) -> Any:
    inverted = cv2.bitwise_not(grayscale)
    coordinates = cv2.findNonZero(inverted)
    if coordinates is None or len(coordinates) < 80:
        return grayscale

    angle = cv2.minAreaRect(coordinates)[-1]
    if angle < -45:
        angle = 90 + angle
    if abs(angle) < 0.15:
        return grayscale

    height, width = grayscale.shape[:2]
    matrix = cv2.getRotationMatrix2D((width / 2, height / 2), angle, 1.0)
    return cv2.warpAffine(
        grayscale,
        matrix,
        (width, height),
        flags=cv2.INTER_CUBIC,
        borderMode=cv2.BORDER_REPLICATE,
    )


def _preprocess_for_ocr(image: Any, cv2: Any, np: Any) -> dict[str, Any]:
    rgb_array = np.array(image.convert("RGB"))
    grayscale = cv2.cvtColor(rgb_array, cv2.COLOR_RGB2GRAY)
    denoised = cv2.fastNlMeansDenoising(grayscale, None, 10, 7, 21)
    clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8)).apply(denoised)
    deskewed = _deskew_image(clahe, cv2)

    adaptive_binary = cv2.adaptiveThreshold(
        deskewed,
        255,
        cv2.ADAPTIVE_THRESH_GAUSSIAN_C,
        cv2.THRESH_BINARY,
        31,
        15,
    )
    cleaned_binary = cv2.morphologyEx(
        adaptive_binary,
        cv2.MORPH_OPEN,
        cv2.getStructuringElement(cv2.MORPH_RECT, (1, 1)),
    )
    return {"grayscale": deskewed, "binary": cleaned_binary}


def _apply_orientation_correction(images: dict[str, Any], pytesseract: Any, lang: str, cv2: Any) -> dict[str, Any]:
    try:
        osd = pytesseract.image_to_osd(images["grayscale"], lang=lang, output_type=pytesseract.Output.DICT)
    except Exception:
        return images

    rotate_value = osd.get("rotate", 0)
    try:
        rotation_degrees = int(rotate_value) % 360
    except (TypeError, ValueError):
        return images

    if rotation_degrees == 0:
        return images

    return {variant: _rotate_image(image, rotation_degrees, cv2) for variant, image in images.items()}


def _postprocess_ocr_text(text: str) -> str:
    postprocessed = unicodedata.normalize("NFKC", text)
    postprocessed = re.sub(r"(?<=\w)-\s*\n\s*(?=\w)", "", postprocessed)
    postprocessed = re.sub(r"[ \t]+\n", "\n", postprocessed)
    postprocessed = re.sub(r"\n{3,}", "\n\n", postprocessed)
    return normalize_extracted_text(postprocessed)


def _safe_float(value: Any, default: float = -1.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _score_ocr_result(data: dict[str, list[Any]], text: str) -> float:
    confidences = [_safe_float(conf) for conf in data.get("conf", [])]
    positive_confidences = [confidence for confidence in confidences if confidence >= 0.0]
    mean_confidence = (sum(positive_confidences) / len(positive_confidences)) / 100.0 if positive_confidences else 0.0

    raw_words = [str(word).strip() for word in data.get("text", []) if str(word).strip()]
    valid_word_count = sum(1 for word in raw_words if re.search(r"\w", word))
    valid_word_ratio = valid_word_count / max(1, len(raw_words))
    noise_ratio = sum(1 for word in raw_words if _token_is_anomalous(word)) / max(1, len(raw_words))

    text_quality = _text_quality_score(text)
    score = (0.50 * mean_confidence) + (0.30 * text_quality) + (0.20 * valid_word_ratio) - (0.15 * noise_ratio)
    return max(0.0, min(1.0, score))


def _select_best_ocr_text(
    images: dict[str, Any],
    pytesseract: Any,
    lang: str,
    ocr_mode: OCRMode,
    tesseract_not_found_error: type[Exception],
) -> str:
    best_score = -1.0
    best_text = ""

    for config, variant in OCR_PASS_CONFIGS[ocr_mode]:
        image = images.get(variant)
        if image is None:
            continue

        try:
            raw_text = pytesseract.image_to_string(image, lang=lang, config=config)
        except tesseract_not_found_error:
            raise
        except Exception:
            continue

        normalized_text = _postprocess_ocr_text(raw_text)
        if not normalized_text:
            continue

        try:
            data = pytesseract.image_to_data(
                image,
                lang=lang,
                config=config,
                output_type=pytesseract.Output.DICT,
            )
            candidate_score = _score_ocr_result(data, normalized_text)
        except tesseract_not_found_error:
            raise
        except Exception:
            candidate_score = _text_quality_score(normalized_text) * 0.5

        if candidate_score > best_score or (candidate_score == best_score and len(normalized_text) > len(best_text)):
            best_score = candidate_score
            best_text = normalized_text

    if best_text:
        return best_text

    fallback_config, fallback_variant = OCR_PASS_CONFIGS[ocr_mode][0]
    fallback_image = images.get(fallback_variant)
    if fallback_image is None:
        return ""
    fallback_text = pytesseract.image_to_string(fallback_image, lang=lang, config=fallback_config)
    return _postprocess_ocr_text(fallback_text)


def ocr_page_to_text(
    input_pdf: str,
    page_index: int,
    lang: str = "vie+eng",
    ocr_mode: OCRMode = OCR_DEFAULT_MODE,
    render_scale: float | None = None,
) -> str:
    if ocr_mode not in OCR_MODES:
        raise ValueError(f"Chế độ OCR không hợp lệ: {ocr_mode}. Chọn một trong {', '.join(OCR_MODES)}.")

    pdfium, pytesseract, tesseract_not_found_error, cv2, np = _load_ocr_dependencies()
    resolved_render_scale = _resolve_render_scale(ocr_mode, render_scale)
    document = pdfium.PdfDocument(str(Path(input_pdf).expanduser().resolve()))

    try:
        page = document[page_index]
        bitmap = page.render(scale=resolved_render_scale)
        image = bitmap.to_pil()

        try:
            preprocessed_images = _preprocess_for_ocr(image, cv2, np)
            preprocessed_images = _apply_orientation_correction(preprocessed_images, pytesseract, lang, cv2)
            ocr_text = _select_best_ocr_text(
                images=preprocessed_images,
                pytesseract=pytesseract,
                lang=lang,
                ocr_mode=ocr_mode,
                tesseract_not_found_error=tesseract_not_found_error,
            )
        except tesseract_not_found_error as error:
            raise RuntimeError(
                "Không tìm thấy Tesseract. Hãy cài Tesseract và language data 'vie' + 'eng' để xử lý PDF scan."
            ) from error
        except RuntimeError as error:
            raise RuntimeError(f"OCR thất bại ở trang {page_index + 1}: {error}") from error
        finally:
            _close_safely(image)
            _close_safely(bitmap)
            _close_safely(page)
    finally:
        _close_safely(document)

    return _postprocess_ocr_text(ocr_text)


def convert_pdf_to_markdown(
    input_pdf: str,
    output_dir: str,
    enable_ocr: bool = True,
    ocr_lang: str = "vie+eng",
    ocr_mode: OCRMode = OCR_DEFAULT_MODE,
    ocr_render_scale: float | None = None,
) -> str:
    input_path = Path(input_pdf).expanduser().resolve()
    output_directory = Path(output_dir).expanduser().resolve()

    if not input_path.is_file():
        raise ValueError("File PDF nguồn không tồn tại.")

    if not output_directory.is_dir():
        raise ValueError("Thư mục lưu không tồn tại.")

    if not os.access(output_directory, os.W_OK):
        raise ValueError("Thư mục lưu không có quyền ghi.")

    if ocr_mode not in OCR_MODES:
        raise ValueError(f"Chế độ OCR không hợp lệ: {ocr_mode}. Chọn một trong {', '.join(OCR_MODES)}.")

    if ocr_render_scale is not None and ocr_render_scale <= 0:
        raise ValueError("Giá trị ocr_render_scale phải lớn hơn 0.")

    reader = PdfReader(str(input_path))
    output_path = resolve_markdown_output_path(str(output_directory), str(input_path))

    sections = [f"# {input_path.stem}"]

    for page_number, page in enumerate(reader.pages, start=1):
        extracted_text = normalize_extracted_text(page.extract_text() or "")

        if enable_ocr and page_needs_ocr(extracted_text):
            page_text = ocr_page_to_text(
                str(input_path),
                page_number - 1,
                lang=ocr_lang,
                ocr_mode=ocr_mode,
                render_scale=ocr_render_scale,
            )
        else:
            page_text = extracted_text

        sections.extend(["", f"## Trang {page_number}", ""])
        if page_text:
            sections.append(page_text)

    markdown_content = "\n".join(sections).rstrip() + "\n"
    output_path.write_text(markdown_content, encoding="utf-8")
    return str(output_path)


__all__ = [
    "OCR_DEFAULT_MODE",
    "OCR_MODES",
    "OCR_MIN_NON_WHITESPACE_CHARACTERS",
    "convert_pdf_to_markdown",
    "extract_pdf_page_range",
    "normalize_extracted_text",
    "ocr_page_to_text",
    "page_needs_ocr",
    "resolve_markdown_output_path",
    "resolve_pdf_range_output_path",
]
