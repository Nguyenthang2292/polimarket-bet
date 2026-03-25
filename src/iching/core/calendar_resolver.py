"""
Resolve Nhat than (day stem/branch) and Nguyet lenh (solar-term month branch).
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone, tzinfo
import unicodedata
import zoneinfo

import eacal

from src.iching.core.tables import CAN_DISPLAY, CHI_DISPLAY


def _get_vietnam_tz() -> tzinfo:
    try:
        return zoneinfo.ZoneInfo("Asia/Ho_Chi_Minh")
    except zoneinfo.ZoneInfoNotFoundError:
        # Windows Python may not include IANA tzdata unless tzdata is installed.
        return timezone(timedelta(hours=7), name="UTC+07")


VIETNAM_TZ = _get_vietnam_tz()

# Even solar-term indices (Tiet) define month branch in Luc Hao.
TIET_INDEX_TO_THANG_CHI: dict[int, str] = {
    0: "dan",
    2: "mao",
    4: "thin",
    6: "Tị",
    8: "ngo",
    10: "mui",
    12: "than",
    14: "dau",
    16: "tuat",
    18: "hoi",
    20: "ty",
    22: "suu",
}

_CAN_WORD_TO_CODE: dict[str, str] = {
    "giap": "giap",
    "at": "at",
    "binh": "binh",
    "dinh": "dinh",
    "mau": "mau",
    "ky": "ky",
    "canh": "canh",
    "tan": "tan",
    "nham": "nham",
    "quy": "quy",
}

_CHI_WORD_TO_CODE: dict[str, str] = {
    "ty": "ty",
    "suu": "suu",
    "dan": "dan",
    "mao": "mao",
    "thin": "thin",
    "Tị": "Tị",
    "ngo": "ngo",
    "mui": "mui",
    "than": "than",
    "dau": "dau",
    "tuat": "tuat",
    "hoi": "hoi",
}


def _normalize_text(text: str) -> str:
    # Replace đ/Đ first — NFD does not decompose the d-with-stroke (U+0110/U+0111)
    # into a base 'd' + combining mark, so it must be handled explicitly.
    text = text.replace("đ", "d").replace("Đ", "D")
    decomposed = unicodedata.normalize("NFD", text)
    stripped = "".join(ch for ch in decomposed if unicodedata.category(ch) != "Mn")
    return " ".join(stripped.replace("-", " ").lower().split())


def _as_vietnam_datetime(dt: datetime | None) -> datetime:
    if dt is None:
        return datetime.now(tz=VIETNAM_TZ)
    if dt.tzinfo is None:
        return dt.replace(tzinfo=VIETNAM_TZ)
    return dt.astimezone(VIETNAM_TZ)


def _parse_day_can_chi(day_cycle_text: str) -> tuple[str, str]:
    normalized = _normalize_text(day_cycle_text)
    parts = normalized.split(" ")
    if len(parts) < 2:
        raise ValueError(f"Unexpected day cycle format: {day_cycle_text!r}")

    can = _CAN_WORD_TO_CODE.get(parts[0])
    chi = _CHI_WORD_TO_CODE.get(parts[1])
    if can is None or chi is None:
        raise ValueError(f"Unable to parse can/chi from: {day_cycle_text!r}")
    return can, chi


def _resolve_month_branch(cal: eacal.EACal, dt_vn: datetime) -> str:
    terms = cal.get_annual_solar_terms(
        dt_vn.year,
        boundary_previous=True,
        boundary_following=True,
    )
    passed_terms = [term for term in terms if term[2] <= dt_vn]
    if not passed_terms:
        raise ValueError(f"No solar term found for datetime: {dt_vn!r}")

    current_term_name, current_term_index, _ = max(passed_terms, key=lambda term: term[2])
    tiet_index = current_term_index if current_term_index % 2 == 0 else current_term_index - 1
    nguyet_chi = TIET_INDEX_TO_THANG_CHI.get(tiet_index)
    if nguyet_chi is None:
        raise ValueError(
            f"Unsupported tiet index {tiet_index} from term {current_term_name!r} at {dt_vn!r}"
        )
    return nguyet_chi


def resolve(dt: datetime | None = None) -> tuple[str, str, str, str]:
    """
    Return tuple:
      (nhat_can, nhat_chi, nguyet_lenh_chi, nhat_than_display)
    """

    dt_vn = _as_vietnam_datetime(dt)
    cal = eacal.EACal(vi=True)

    day_cycle_text = cal.get_cycle_day(dt_vn)
    nhat_can, nhat_chi = _parse_day_can_chi(day_cycle_text)
    nguyet_chi = _resolve_month_branch(cal, dt_vn)
    nhat_than_display = f"{CAN_DISPLAY[nhat_can]}-{CHI_DISPLAY[nhat_chi]}"

    return nhat_can, nhat_chi, nguyet_chi, nhat_than_display

