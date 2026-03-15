"""I Ching module exports."""

from __future__ import annotations

from src.iching.core.data_models import HaoInfo, IChingResult
from src.iching.core.dom_parser import IChingDomParser
from src.iching.core.hexagram import analyze_line, generate_ns_string, group_string, prepare_hexagram
from src.iching.core.playwright_automation import PlaywrightIChingClient
from src.iching.predict.constants import (
    HOA,
    KIM,
    MOC,
    THO,
    THUY,
    WU_HANG_BI_KHAC,
    WU_HANG_DICT,
    WU_HANG_DUOC_SINH,
    WU_HANG_LIST,
    WU_HANG_TUONG_KHAC,
    WU_HANG_TUONG_KHAC_PAIRS,
    WU_HANG_TUONG_SINH,
    WU_HANG_TUONG_SINH_PAIRS,
    YANG,
    YIN,
    YIN_YANG_VALUES,
)
from src.iching.predict.dia_chi import DIA_CHI_DICT, DIA_CHI_LIST, LUC_HOP_DICT, LUC_HOP_PAIRS, LUC_XUNG_DICT, LUC_XUNG_PAIRS, DiaChi
from src.iching.predict.thien_can import THIEN_CAN_DICT, THIEN_CAN_LIST, ThienCan
from src.iching.utils.helpers import ensure_utf8_stdout, get_font

# Optional imports to keep package importable without legacy Selenium stack.
try:
    from src.iching.core.image_generator import create_hexagram_image
except Exception:  # pragma: no cover - optional dependency
    create_hexagram_image = None

try:
    from src.iching.core.result_extractor import IChingResultExtractor
except Exception:  # pragma: no cover - optional dependency
    IChingResultExtractor = None

try:
    from src.iching.core.web_automation import fill_web_form
except Exception:  # pragma: no cover - optional dependency
    fill_web_form = None


__all__ = [
    "generate_ns_string",
    "group_string",
    "analyze_line",
    "prepare_hexagram",
    "create_hexagram_image",
    "fill_web_form",
    "IChingResult",
    "HaoInfo",
    "IChingResultExtractor",
    "IChingDomParser",
    "PlaywrightIChingClient",
    "YANG",
    "YIN",
    "YIN_YANG_VALUES",
    "KIM",
    "MOC",
    "THUY",
    "HOA",
    "THO",
    "WU_HANG_LIST",
    "WU_HANG_DICT",
    "WU_HANG_TUONG_SINH",
    "WU_HANG_DUOC_SINH",
    "WU_HANG_TUONG_SINH_PAIRS",
    "WU_HANG_TUONG_KHAC",
    "WU_HANG_BI_KHAC",
    "WU_HANG_TUONG_KHAC_PAIRS",
    "DiaChi",
    "DIA_CHI_LIST",
    "DIA_CHI_DICT",
    "LUC_HOP_PAIRS",
    "LUC_XUNG_PAIRS",
    "LUC_HOP_DICT",
    "LUC_XUNG_DICT",
    "ThienCan",
    "THIEN_CAN_LIST",
    "THIEN_CAN_DICT",
    "ensure_utf8_stdout",
    "get_font",
]
