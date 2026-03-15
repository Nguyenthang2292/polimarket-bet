"""
I Ching result information extractor using Google Gemini API (google-genai SDK).

Follows the same model-resolution and fallback pattern as src/enrichment/gemini_text_client.py,
with added multimodal (image + text) support required for reading screenshots.
"""

from __future__ import annotations

import json
import logging
import os
import re
from dataclasses import replace
from pathlib import Path
from typing import Any, Optional, cast

from src.iching.core.data_models import IChingResult

_log = logging.getLogger(__name__)

# Fallback models tried in order when auto-discovery fails or the resolved model errors.
# Mirrors the intent of GeminiTextClient with explicit vision-capable candidates.
_FALLBACK_MODELS = [
    "gemini-3-flash-preview",
    "gemini-1.5-pro",
    "gemini-1.5-flash",
]

_AUTO_MODEL_VALUES = {"", "auto", "latest"}


class _GeminiVisionClient:
    """
    Internal multimodal Gemini client (image + text).

    Model resolution mirrors src/enrichment/gemini_text_client.GeminiTextClient:
    - If model="auto"/"latest"/"": auto-discovers the latest generateContent-capable model.
    - Otherwise uses the model name as-is.
    On call failure, falls back through _FALLBACK_MODELS in order.
    """

    def __init__(self, api_key: str, model: str = "auto") -> None:
        self.api_key = api_key
        self._requested_model = model.strip().lower()
        self._client = self._build_client(api_key)
        self._resolved_model: str | None = None

    @staticmethod
    def _build_client(api_key: str) -> Any:
        try:
            from google import genai  # type: ignore[import-not-found]
        except ImportError as exc:
            raise ImportError(
                "google-genai package is required. Install with: pip install google-genai"
            ) from exc
        return genai.Client(api_key=api_key)

    # ------------------------------------------------------------------
    # Model resolution (same algorithm as GeminiTextClient)
    # ------------------------------------------------------------------

    def _resolve_model(self) -> str:
        if self._resolved_model is not None:
            return self._resolved_model

        if self._requested_model not in _AUTO_MODEL_VALUES:
            self._resolved_model = self._requested_model
            return self._resolved_model

        try:
            self._resolved_model = self._discover_latest_model()
            _log.info(f"Auto-discovered Gemini model: {self._resolved_model}")
        except Exception as exc:
            self._resolved_model = _FALLBACK_MODELS[0]
            _log.warning(f"Model auto-discovery failed ({exc}), dùng fallback: {self._resolved_model}")

        return self._resolved_model

    def _discover_latest_model(self) -> str:
        """Identical ranking logic to GeminiTextClient._discover_latest_model."""
        candidates: list[str] = []
        for item in self._client.models.list():
            name = getattr(item, "name", None)
            if not isinstance(name, str):
                continue
            model_name = name.rsplit("/", maxsplit=1)[-1]
            if not re.match(r"^gemini-\d", model_name):
                continue
            if not self._supports_generate_content(item):
                continue
            candidates.append(model_name)

        if not candidates:
            raise ValueError("Không tìm thấy Gemini model nào từ API")

        return max(candidates, key=self._model_rank)

    @staticmethod
    def _supports_generate_content(model: Any) -> bool:
        methods = getattr(model, "supported_generation_methods", None)
        if methods is None:
            methods = getattr(model, "supportedGenerationMethods", None)
        if not isinstance(methods, list):
            return True
        normalized = {str(m).strip().lower() for m in cast(list[Any], methods)}
        return "generatecontent" in normalized

    @staticmethod
    def _model_rank(model_name: str) -> tuple[int, ...]:
        numbers = tuple(int(t) for t in re.findall(r"\d+", model_name))
        if not numbers:
            return (0,)
        preview_bonus = 1 if any(t in model_name.lower() for t in ("preview", "exp", "experimental")) else 0
        return numbers + (preview_bonus,)

    # ------------------------------------------------------------------
    # API call with model fallback
    # ------------------------------------------------------------------

    def generate_with_image(self, image_path: str, prompt: str) -> str:
        """
        Gửi ảnh + prompt lên Gemini. Nếu model chính lỗi, thử fallback theo thứ tự.
        """
        primary = self._resolve_model()
        models_to_try = [primary] + [m for m in _FALLBACK_MODELS if m != primary]

        last_exc: Exception | None = None
        for attempt_model in models_to_try:
            try:
                _log.info(f"Gọi Gemini model: {attempt_model}")
                result = self._call_api(attempt_model, image_path, prompt)
                self._resolved_model = attempt_model  # cache model đang hoạt động
                return result
            except Exception as exc:
                _log.warning(f"Model {attempt_model} thất bại: {exc}")
                last_exc = exc

        raise RuntimeError(f"Tất cả Gemini models đều thất bại. Lỗi cuối: {last_exc}")

    def _call_api(self, model: str, image_path: str, prompt: str) -> str:
        try:
            from google.genai import types  # type: ignore[import-not-found]
        except ImportError:
            from google import genai as _g  # type: ignore[import-not-found]
            types = _g.types

        suffix = Path(image_path).suffix.lower()
        mime_type = "image/png" if suffix == ".png" else "image/jpeg"

        with open(image_path, "rb") as f:
            image_bytes = f.read()

        response = self._client.models.generate_content(
            model=model,
            contents=[
                types.Part.from_bytes(data=image_bytes, mime_type=mime_type),
                prompt,
            ],
        )

        # Parse response — same logic as GeminiTextClient._parse_response
        text = getattr(response, "text", None)
        if isinstance(text, str) and text.strip():
            return text.strip()

        candidates = getattr(response, "candidates", None)
        if isinstance(candidates, list):
            parts: list[str] = []
            for candidate in cast(list[Any], candidates):
                content = getattr(candidate, "content", None)
                cparts = getattr(content, "parts", None)
                if not isinstance(cparts, list):
                    continue
                for part in cast(list[Any], cparts):
                    part_text = getattr(part, "text", None)
                    if isinstance(part_text, str) and part_text.strip():
                        parts.append(part_text.strip())
            if parts:
                return "\n".join(parts)

        raise ValueError("Gemini response không chứa nội dung text")


class IChingResultExtractor:
    """Trích xuất thông tin từ ảnh kết quả I Ching sử dụng Gemini API."""

    def __init__(self, api_key: Optional[str] = None) -> None:
        """
        Khởi tạo IChingResultExtractor.

        Args:
            api_key: Google Gemini API key. Nếu None, đọc từ env var GEMINI_TEXT_API_KEY.
        """
        resolved_key = api_key or os.environ.get("GEMINI_TEXT_API_KEY", "")
        if not resolved_key:
            raise ValueError(
                "Gemini API key chưa được cung cấp. "
                "Set env var GEMINI_TEXT_API_KEY hoặc truyền api_key vào constructor."
            )
        model = os.environ.get("GEMINI_TEXT_MODEL", "auto")
        self._vision_client = _GeminiVisionClient(api_key=resolved_key, model=model)
        _log.info("Đã khởi tạo IChingResultExtractor (google-genai SDK)")

    def extract_from_image(self, image_path: str) -> Optional[IChingResult]:
        """
        Trích xuất thông tin từ ảnh kết quả I Ching.

        Args:
            image_path: Đường dẫn đến file ảnh screenshot

        Returns:
            IChingResult object nếu thành công, None nếu thất bại
        """
        _log.info(f"Bắt đầu trích xuất thông tin từ ảnh: {image_path}")

        try:
            # Tạo prompt chuyên biệt cho I Ching
            prompt = self._create_extraction_prompt()

            # Gọi Gemini API để phân tích ảnh
            _log.info("Đang gửi ảnh lên Google Gemini để trích xuất thông tin...")
            response_text = self._vision_client.generate_with_image(image_path, prompt)

            # Parse response
            result = self._parse_response(response_text)

            if result:
                _log.info("Đã trích xuất thông tin thành công!")
                _log.info(f"Nhật thần: {result.nhat_than}")
                _log.info(f"Nguyệt lệnh: {result.nguyet_lenh}")
                _log.info(f"Thế: Hào {result.the_vi_tri}, Ứng: Hào {result.ung_vi_tri}")
                if result.tk_vi_tri:
                    _log.info(f"TK: Hào {', '.join(map(str, result.tk_vi_tri))}")

                # Log hào động
                hao_dong_trai = [h.hao for h in result.que_trai if h.is_dong]
                hao_dong_phai = [h.hao for h in result.que_phai if h.is_dong]
                if hao_dong_trai:
                    _log.info(f"Hào động quẻ trái: {', '.join(map(str, hao_dong_trai))}")
                if hao_dong_phai:
                    _log.info(f"Hào động quẻ phải: {', '.join(map(str, hao_dong_phai))}")
                if not hao_dong_trai and not hao_dong_phai:
                    _log.info("Không có hào động")

                # Log P.Thần cho các hào có giá trị
                phuc_than_info = [(h.hao, h.phuc_than) for h in result.que_trai if h.phuc_than]
                if phuc_than_info:
                    _log.info("P.Thần (quẻ trái): " + ", ".join([f"Hào {h}: {pt}" for h, pt in phuc_than_info]))

            return result

        except Exception as e:
            _log.error(f"Lỗi khi trích xuất thông tin: {e}")
            return None

    def _create_extraction_prompt(self) -> str:
        """
        Tạo prompt chuyên biệt để trích xuất thông tin I Ching.

        Returns:
            Prompt string
        """
        return """Bạn là chuyên gia phân tích ảnh kết quả Lục Hào (I Ching).
Nhiệm vụ của bạn là trích xuất thông tin chi tiết từ ảnh kết quả divination.

Hãy phân tích ảnh và trích xuất các thông tin sau:

1. **Nhật thần**: Tìm trong phần thông tin chung, có dòng "Nhật thần:" (ví dụ: "Sửu-Thổ")

2. **Nguyệt lệnh**: Tìm trong phần thông tin chung, có dòng "Nguyệt lệnh:" (ví dụ: "Tý-Thủy")

3. **Quẻ bên trái**: Tìm bảng đầu tiên (bên trái) với các cột: "Hào", "T/Ư", "Lục Thân", "Can Chi", "P.Thần", "T.K"
   - Đọc 6 hào từ dưới lên (hào 1 ở dưới cùng, hào 6 ở trên cùng)
   - Với mỗi hào, trích xuất:
     * Hào số (1-6)
     * Lục Thân (Thế, Ứng, Phụ Mẫu, Tử Tôn, Thê Tài, Quan Quỷ, Huynh Đệ)
     * Can Chi (ví dụ: "Tý-Thủy", "Dần-Mộc")
     * P.Thần (Phục Thần): Từ cột "P.Thần", lấy giá trị. Nếu là "-" hoặc rỗng, để null.
       Nếu có giá trị (ví dụ: tên Can Chi), lưu vào phuc_than
   - Xác định vị trí Thế: tìm hào có "Thế" trong cột T/Ư
   - Xác định vị trí Ứng: tìm hào có "Ứng" trong cột T/Ư
   - Xác định vị trí TK: tìm các hào có "K" trong cột T.K
   - **Xác định hào động (RẤT QUAN TRỌNG - ĐỌC KỸ)**:
     * BƯỚC 1: Trước tiên, hãy QUÉT TOÀN BỘ BẢNG và liệt kê TẤT CẢ các hào có dấu hiệu màu đỏ:
       - Quét từng hàng từ dưới lên (hào 1 đến hào 6)
       - Ghi chú lại: "Hào X có text đỏ" hoặc "Hào Y có vạch đỏ trong hexagram"
       - Ví dụ: "Tìm thấy: Hào 3 có text màu đỏ (Lục Thân và Can Chi), Hào 5 có text màu đỏ (Lục Thân và Can Chi)"
     * BƯỚC 2: Sau khi liệt kê xong, đánh dấu is_dong: true cho TẤT CẢ các hào đã liệt kê
     * Hào động được đánh dấu bằng MỘT TRONG CÁC CÁCH sau:
       - Có text màu đỏ trong các cột của hàng đó (ví dụ: Lục Thân màu đỏ, Can Chi màu đỏ, hoặc cả hai)
       - Được đánh dấu màu đỏ trong biểu đồ hexagram visual (các vạch màu đỏ)
     * VÍ DỤ CỤ THỂ:
       - Nếu thấy hàng thứ 3 từ dưới lên có "Thê Tài" và "Ngọ-Hỏa" màu đỏ → Hào 3 là hào động (is_dong: true)
       - Nếu thấy hàng thứ 5 từ dưới lên có "Huynh Đệ" và "Hợi-Thủy" màu đỏ → Hào 5 là hào động (is_dong: true)
       - Nếu một hàng KHÔNG có text đỏ, KHÔNG có vạch đỏ → Hào đó không động (is_dong: false)
     * QUAN TRỌNG:
       - Hào số được đếm từ DƯỚI LÊN: Hào 1 = hàng dưới cùng, Hào 6 = hàng trên cùng
       - KHÔNG nhầm lẫn: cột T.K có "K" KHÔNG có nghĩa là hào động
       - CÓ THỂ CÓ NHIỀU HÀO ĐỘNG (ví dụ: cả Hào 3 và Hào 5 đều động)
       - Phải kiểm tra TẤT CẢ 6 hàng, không được bỏ sót
     * Đánh dấu is_dong: true cho các hào động, is_dong: false cho các hào không động

4. **Quẻ bên phải**: Tìm bảng thứ hai (bên phải) với các cột: "Lục Thân", "Can Chi", "Lục Thú", "T.K", "Hào"
   - Đọc 6 hào từ dưới lên
   - Với mỗi hào, trích xuất:
     * Hào số (1-6)
     * Lục Thân
     * Can Chi
     * Lục Thú (Thanh Long, Chu Tước, Câu Trần, Đằng Xà, Bạch Hổ, Huyền Vũ)
   - **LƯU Ý**: Không cần xác định hào động cho quẻ phải. Tất cả hào trong quẻ phải đều có is_dong: false

**QUAN TRỌNG**: Bạn PHẢI trả về kết quả dưới dạng JSON hợp lệ,
không có markdown code block, không có text thừa. Chỉ trả về JSON thuần.

Format JSON:
{
  "nhat_than": "Sửu-Thổ",
  "nguyet_lenh": "Tý-Thủy",
  "que_trai": [
    {"hao": 1, "luc_than": "Thê Tài", "can_chi": "Tý-Thủy", "is_dong": false, "phuc_than": null},
    {"hao": 2, "luc_than": "Quan Quỷ", "can_chi": "Dần-Mộc", "is_dong": true, "phuc_than": "Giáp Tý"},
    {"hao": 3, "luc_than": "Huynh Đệ", "can_chi": "Thìn-Thổ", "is_dong": false, "phuc_than": null},
    {"hao": 4, "luc_than": "Phụ Mẫu", "can_chi": "Ngọ-Hỏa", "is_dong": false, "phuc_than": null},
    {"hao": 5, "luc_than": "Tử Tôn", "can_chi": "Thân-Kim", "is_dong": false, "phuc_than": null},
    {"hao": 6, "luc_than": "Huynh Đệ", "can_chi": "Tuất-Thổ", "is_dong": false, "phuc_than": null}
  ],
  "que_phai": [
    {"hao": 1, "luc_than": "Thê Tài", "can_chi": "Tý-Thủy", "luc_thu": "Thanh Long", "is_dong": false},
    {"hao": 2, "luc_than": "Quan Quỷ", "can_chi": "Dần-Mộc", "luc_thu": "Chu Tước", "is_dong": false},
    {"hao": 3, "luc_than": "Huynh Đệ", "can_chi": "Thìn-Thổ", "luc_thu": "Câu Trần", "is_dong": false},
    {"hao": 4, "luc_than": "Phụ Mẫu", "can_chi": "Ngọ-Hỏa", "luc_thu": "Đằng Xà", "is_dong": false},
    {"hao": 5, "luc_than": "Tử Tôn", "can_chi": "Thân-Kim", "luc_thu": "Bạch Hổ", "is_dong": false},
    {"hao": 6, "luc_than": "Huynh Đệ", "can_chi": "Tuất-Thổ", "luc_thu": "Huyền Vũ", "is_dong": false}
  ],
  "the_vi_tri": 4,
  "ung_vi_tri": 1,
  "tk_vi_tri": [6]
}

Lưu ý:
- Hào số được đếm từ dưới lên (hào 1 = dưới cùng, hào 6 = trên cùng)
- Nếu không tìm thấy TK, để "tk_vi_tri": null
- Đảm bảo tất cả 6 hào được liệt kê đầy đủ cho cả quẻ trái và quẻ phải
- Chỉ trả về JSON, không có text giải thích thêm"""

    def _parse_response(self, response_text: str) -> Optional[IChingResult]:
        """
        Parse response từ Gemini thành IChingResult object.

        Args:
            response_text: Text response từ Gemini

        Returns:
            IChingResult object nếu thành công, None nếu thất bại
        """
        try:
            # Tìm JSON trong response (có thể có markdown code block)
            json_text = self._extract_json_from_response(response_text)

            if not json_text:
                _log.warning("Không tìm thấy JSON trong response")
                return None

            # Parse JSON
            data = json.loads(json_text)

            # Validate và tạo IChingResult
            result = IChingResult.from_dict(data)

            # Validate số lượng hào
            if len(result.que_trai) != 6:
                _log.warning(f"Quẻ trái có {len(result.que_trai)} hào, mong đợi 6 hào")

            if len(result.que_phai) != 6:
                _log.warning(f"Quẻ phải có {len(result.que_phai)} hào, mong đợi 6 hào")

            # Kiểm tra tính nhất quán hào động TRƯỚC KHI đồng bộ (để phát hiện lỗi từ Gemini API)
            hao_dong_trai_original = [h.hao for h in result.que_trai if h.is_dong]
            hao_dong_phai_original = [h.hao for h in result.que_phai if h.is_dong]
            if set(hao_dong_trai_original) != set(hao_dong_phai_original):
                _log.warning(
                    f"Phát hiện hào động không nhất quán từ Gemini API - "
                    f"Quẻ trái: {hao_dong_trai_original}, Quẻ phải: {hao_dong_phai_original}. "
                    f"Sẽ tự động đồng bộ để quẻ phải tương ứng với quẻ trái."
                )

            # Đồng bộ hào động: Hào động ở quẻ phải tương ứng với quẻ trái
            self._sync_hao_dong(result)

            # Validation logic: Kiểm tra tính hợp lý của kết quả
            self._validate_result(result)

            return result

        except json.JSONDecodeError as e:
            _log.error(f"Lỗi parse JSON: {e}")
            _log.info(f"Response text: {response_text[:500]}...")
            return None
        except Exception as e:
            _log.error(f"Lỗi khi parse response: {e}")
            return None

    def _sync_hao_dong(self, result: IChingResult) -> None:
        """
        Đồng bộ hào động từ quẻ trái sang quẻ phải.
        Hào động ở quẻ phải tương ứng với quẻ trái (cùng số hào).

        Args:
            result: IChingResult object cần đồng bộ
        """
        # Tìm tất cả hào động ở quẻ trái
        hao_dong_trai = [h.hao for h in result.que_trai if h.is_dong]

        if not hao_dong_trai:
            # Không có hào động ở quẻ trái, đảm bảo tất cả hào ở quẻ phải đều không động
            # HaoInfo is frozen, so we need to create new objects
            new_que_phai = [replace(hao, is_dong=False) if hao.is_dong else hao for hao in result.que_phai]
            # Use object.__setattr__ to modify frozen dataclass field
            object.__setattr__(result, "que_phai", new_que_phai)
            return

        # Convert to set for O(1) membership checks
        hao_dong_trai_set = set(hao_dong_trai)

        # Đồng bộ: Set is_dong: true cho các hào tương ứng ở quẻ phải
        new_que_phai = [
            replace(hao, is_dong=is_in) if hao.is_dong != is_in else hao
            for hao in result.que_phai
            for is_in in [hao.hao in hao_dong_trai_set]
        ]

        # Use object.__setattr__ to modify frozen dataclass field
        object.__setattr__(result, "que_phai", new_que_phai)

        _log.info(
            f"Đã đồng bộ hào động: Quẻ trái có Hào {', '.join(map(str, hao_dong_trai))} động "
            f"→ Quẻ phải cũng có các hào này động"
        )

    def _validate_result(self, result: IChingResult) -> None:
        """
        Kiểm tra tính hợp lý của kết quả trích xuất.

        Args:
            result: IChingResult object cần validate
        """
        # Kiểm tra hào số hợp lệ (1-6)
        for hao in result.que_trai:
            if hao.hao < 1 or hao.hao > 6:
                _log.warning(f"Quẻ trái: Hào số không hợp lệ: {hao.hao} (phải từ 1-6)")

        for hao in result.que_phai:
            if hao.hao < 1 or hao.hao > 6:
                _log.warning(f"Quẻ phải: Hào số không hợp lệ: {hao.hao} (phải từ 1-6)")

        # Kiểm tra Thế và Ứng hợp lệ
        if result.the_vi_tri is not None:
            if result.the_vi_tri < 1 or result.the_vi_tri > 6:
                _log.warning(f"Vị trí Thế không hợp lệ: {result.the_vi_tri} (phải từ 1-6)")

        if result.ung_vi_tri is not None:
            if result.ung_vi_tri < 1 or result.ung_vi_tri > 6:
                _log.warning(f"Vị trí Ứng không hợp lệ: {result.ung_vi_tri} (phải từ 1-6)")

        # Kiểm tra Thế và Ứng không trùng nhau (chỉ khi cả hai đều không None)
        if result.the_vi_tri is not None and result.ung_vi_tri is not None:
            if result.the_vi_tri == result.ung_vi_tri:
                _log.warning(f"Thế và Ứng trùng nhau ở Hào {result.the_vi_tri} (thường không xảy ra)")

        # Kiểm tra TK hợp lệ
        if result.tk_vi_tri:
            for tk in result.tk_vi_tri:
                if tk < 1 or tk > 6:
                    _log.warning(f"Vị trí TK không hợp lệ: {tk} (phải từ 1-6)")

        # Kiểm tra hào động: đếm số lượng và cảnh báo nếu có vấn đề
        hao_dong_trai = [h.hao for h in result.que_trai if h.is_dong]
        hao_dong_phai = [h.hao for h in result.que_phai if h.is_dong]

        # Cảnh báo nếu không có hào động nào (có thể đúng, nhưng cần kiểm tra)
        if not hao_dong_trai and not hao_dong_phai:
            _log.info("Lưu ý: Không có hào động nào được phát hiện. Hãy kiểm tra ảnh gốc để xác nhận.")

        # Kiểm tra số lượng hào động hợp lý (thường từ 0-6)
        # Dùng set union để đếm số hào động duy nhất (tránh double-count vì _sync_hao_dong đã đồng bộ)
        unique_hao_dong = set(hao_dong_trai) | set(hao_dong_phai)
        total_dong = len(unique_hao_dong)
        if total_dong > 6:
            _log.warning(f"Số hào động duy nhất ({total_dong}) vượt quá 6. Có thể có lỗi trong trích xuất.")

        # Kiểm tra hào số trùng lặp
        hao_numbers_trai = [h.hao for h in result.que_trai]
        hao_numbers_phai = [h.hao for h in result.que_phai]

        if len(hao_numbers_trai) != len(set(hao_numbers_trai)):
            _log.warning("Quẻ trái: Có hào số trùng lặp!")

        if len(hao_numbers_phai) != len(set(hao_numbers_phai)):
            _log.warning("Quẻ phải: Có hào số trùng lặp!")

    def _extract_json_from_response(self, response_text: str) -> Optional[str]:
        """
        Trích xuất JSON từ response text (có thể có markdown code block).

        Args:
            response_text: Response text từ Gemini

        Returns:
            JSON string nếu tìm thấy, None nếu không
        """
        # Loại bỏ markdown code block nếu có
        response_text = response_text.strip()

        # Tìm JSON object trong text
        # Thử tìm từ { đến }
        start_idx = response_text.find("{")
        if start_idx == -1:
            return None

        # Tìm closing brace tương ứng
        brace_count = 0
        end_idx = start_idx

        for i in range(start_idx, len(response_text)):
            if response_text[i] == "{":
                brace_count += 1
            elif response_text[i] == "}":
                brace_count -= 1
                if brace_count == 0:
                    end_idx = i + 1
                    break

        if brace_count != 0:
            _log.warning("Không tìm thấy JSON object đầy đủ")
            return None

        json_text = response_text[start_idx:end_idx]

        # Loại bỏ markdown code block markers nếu có
        json_text = re.sub(r"^```json\s*", "", json_text, flags=re.IGNORECASE)
        json_text = re.sub(r"^```\s*", "", json_text)
        json_text = re.sub(r"\s*```$", "", json_text)
        json_text = json_text.strip()

        return json_text
