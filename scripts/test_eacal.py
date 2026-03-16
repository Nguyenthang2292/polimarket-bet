"""
Kiểm tra thư viện eacal — in thông tin ngày hiện tại theo lịch Tiết Khí.

Chạy:
    python scripts/test_eacal.py
"""

from __future__ import annotations

import sys
from datetime import datetime, timedelta, timezone, tzinfo
from typing import Protocol, cast
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import eacal

# ---------------------------------------------------------------------------
# Stdout UTF-8 (Windows cmd/PowerShell)
# ---------------------------------------------------------------------------

class _SupportsReconfigure(Protocol):
    def reconfigure(self, *, encoding: str) -> None: ...


if hasattr(sys.stdout, "reconfigure"):
    cast(_SupportsReconfigure, sys.stdout).reconfigure(encoding="utf-8")

# ---------------------------------------------------------------------------
# Timezone
# ---------------------------------------------------------------------------

def _get_vietnam_tz() -> tzinfo:
    try:
        return ZoneInfo("Asia/Ho_Chi_Minh")
    except ZoneInfoNotFoundError:
        # Windows Python thiếu IANA tz database (cần cài gói tzdata)
        return timezone(timedelta(hours=7), name="UTC+07")


VIETNAM_TZ = _get_vietnam_tz()

# ---------------------------------------------------------------------------
# Bảng Ngũ Hành — Địa Chi & Thiên Can
# ---------------------------------------------------------------------------

# Ngũ Hành của 12 Địa Chi
CHI_NGU_HANH: dict[str, str] = {
    "tý": "Thủy",
    "sửu": "Thổ",
    "dần": "Mộc",
    "mão": "Mộc",
    "thìn": "Thổ",
    "tỵ": "Hỏa",
    "ngọ": "Hỏa",
    "mùi": "Thổ",
    "thân": "Kim",
    "dậu": "Kim",
    "tuất": "Thổ",
    "hợi": "Thủy",
}

# Ngũ Hành của 10 Thiên Can
CAN_NGU_HANH: dict[str, str] = {
    "giáp": "Mộc",
    "ất": "Mộc",
    "bính": "Hỏa",
    "đinh": "Hỏa",
    "mậu": "Thổ",
    "kỷ": "Thổ",
    "canh": "Kim",
    "tân": "Kim",
    "nhâm": "Thủy",
    "quý": "Thủy",
}

# Nguyệt lệnh: chỉ số Tiết (chẵn) → Địa Chi cai quản tháng
# Tiết (index chẵn) khai mở tháng; Trung khí (index lẻ) là điểm giữa tháng.
TIET_INDEX_TO_CHI: dict[int, str] = {
    0: "dần",   # Lập xuân
    2: "mão",   # Kinh trập
    4: "thìn",  # Thanh minh
    6: "tỵ",    # Lập hạ
    8: "ngọ",   # Mang chủng
    10: "mùi",  # Tiểu thử
    12: "thân", # Lập thu
    14: "dậu",  # Bạch lộ
    16: "tuất", # Hàn lộ
    18: "hợi",  # Lập đông
    20: "tý",   # Đại tuyết
    22: "sửu",  # Tiểu hàn
}

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _split_can_chi(can_chi: str) -> tuple[str, str]:
    """Tách 'kỷ sửu' → ('kỷ', 'sửu')."""
    parts = can_chi.strip().lower().split()
    return parts[0], parts[1]


def _chi_with_element(chi: str) -> str:
    """'sửu' → 'Sửu Thổ'."""
    return f"{chi.title()} {CHI_NGU_HANH.get(chi, '?')}"


def _can_chi_with_elements(can_chi: str) -> str:
    """'kỷ sửu' → 'Kỷ(Thổ) Sửu(Thổ)'."""
    can, chi = _split_can_chi(can_chi)
    can_el = CAN_NGU_HANH.get(can, "?")
    chi_el = CHI_NGU_HANH.get(chi, "?")
    return f"{can.title()}({can_el})  {chi.title()}({chi_el})"


def _find_current_and_next_term(
    cal: eacal.EACal,
    dt: datetime,
) -> tuple[tuple[str, int, datetime], tuple[str, int, datetime] | None]:
    """Trả về (tiết_hiện_tại, tiết_kế_tiếp)."""
    terms = cal.get_annual_solar_terms(
        dt.year,
        boundary_previous=True,
        boundary_following=True,
    )
    passed   = [(n, i, ts) for n, i, ts in terms if ts <= dt]
    upcoming = [(n, i, ts) for n, i, ts in terms if ts > dt]

    current   = max(passed,   key=lambda t: t[2]) if passed   else terms[0]
    next_term = min(upcoming, key=lambda t: t[2]) if upcoming else None
    return current, next_term


def _nguyet_lenh_chi(current_term_idx: int) -> str:
    """
    Tra Địa Chi Nguyệt lệnh từ Tiết đang cai quản.
    Nếu đang ở Trung khí (index lẻ) thì quay về Tiết liền trước (index chẵn).
    """
    tiet_idx = current_term_idx if current_term_idx % 2 == 0 else current_term_idx - 1
    return TIET_INDEX_TO_CHI.get(tiet_idx % 24, "?")

# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main() -> None:
    now = datetime.now(tz=VIETNAM_TZ)
    cal = eacal.EACal(vi=True)

    # Can Chi năm / tháng / ngày
    can_nam, can_thang, can_ngay = cal.get_cycle_ymd(now)

    # Can & Chi riêng của ngày
    _, chi_ngay = _split_can_chi(can_ngay)

    # Tiết Khí hiện tại & kế tiếp
    current_term, next_term = _find_current_and_next_term(cal, now)
    term_name, term_idx, term_dt = current_term
    term_type = "Tiết" if term_idx % 2 == 0 else "Trung khí"

    # Nguyệt lệnh (Địa Chi cai quản tháng hiện tại theo Tiết Khí)
    nguyet_lenh_chi = _nguyet_lenh_chi(term_idx)

    # In -------------------------------------------------------------------
    W = 54
    print("=" * W)
    print("  LỊCH TIẾT KHÍ — NGÀY HIỆN TẠI (UTC+7)")
    print("=" * W)
    print(f"  Thời điểm  : {now.strftime('%H:%M  %d/%m/%Y')}")
    print()
    # Năm: Can Chi đầy đủ + Ngũ Hành
    print(f"  Năm (Tuế)  : {_can_chi_with_elements(can_nam)}")
    # Nguyệt lệnh: Địa Chi của tháng theo Tiết Khí + Ngũ Hành
    print(f"  Nguyệt lệnh: {_chi_with_element(nguyet_lenh_chi)}"
          f"   (Can Chi: {can_thang.title()})")
    # Nhật Thần: Địa Chi của ngày + Ngũ Hành
    print(f"  Nhật Thần  : {_chi_with_element(chi_ngay)}"
          f"   (Can Chi: {can_ngay.title()})")
    print()
    # Tiết Khí đang cai quản
    print(f"  Tiết Khí   : {term_name.title()}  ({term_type}  ·  index {term_idx})")
    print(f"    Bắt đầu  : {term_dt.strftime('%H:%M  %d/%m/%Y')}")

    if next_term:
        nt_name, nt_idx, nt_dt = next_term
        nt_type = "Tiết" if nt_idx % 2 == 0 else "Trung khí"
        delta = nt_dt - now
        days  = delta.days
        hours, rem = divmod(delta.seconds, 3600)
        minutes = rem // 60
        print(f"  Kế tiếp    : {nt_name.title()}  ({nt_type})")
        print(f"    Bắt đầu  : {nt_dt.strftime('%H:%M  %d/%m/%Y')}")
        print(f"    Còn      : {days} ngày  {hours} giờ  {minutes} phút")

    print("=" * W)


if __name__ == "__main__":
    main()
