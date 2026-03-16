"""
Pure analysis functions for Luc Hao Nap Giap.
Only imports constants from tables.py.
"""

from __future__ import annotations

from src.iching.core.tables import CAN_ORDER, CHI_ORDER, LUC_HOP, LUC_XUNG


def calc_tuan_khong(nhat_can: str, nhat_chi: str) -> frozenset[str]:
    """Return two dia chi that are Tuan Khong for a given day stem/branch."""
    can_idx = CAN_ORDER.index(nhat_can)
    chi_idx = CHI_ORDER.index(nhat_chi)
    tuan_start = (chi_idx - can_idx) % 12
    return frozenset(
        {
            CHI_ORDER[(tuan_start + 10) % 12],
            CHI_ORDER[(tuan_start + 11) % 12],
        }
    )


def is_luc_xung(di_chi_6: list[str]) -> bool:
    """True if all 3 opposed pairs (1-4,2-5,3-6) are Luc Xung."""
    return all(LUC_XUNG.get(di_chi_6[i]) == di_chi_6[i + 3] for i in range(3))


def is_luc_hop(di_chi_6: list[str]) -> bool:
    """True if all 3 opposed pairs (1-4,2-5,3-6) are Luc Hop."""
    return all(LUC_HOP.get(di_chi_6[i]) == di_chi_6[i + 3] for i in range(3))


def cung_label(palace_pos: int) -> str | None:
    """Return Cung label based on palace position."""
    if palace_pos == 6:
        return "Du Hồn"
    if palace_pos == 7:
        return "Quy Hồn"
    return None


def calc_ngan_label(moving: list[bool], di_chi_phai: list[str], di_chi_trai: list[str]) -> str | None:
    """
    Phan Ngam: every moving line has transformed chi xung with original.
    Phuc Ngam: every moving line has transformed chi equal to original.
    """
    moving_indices = [i for i, is_moving in enumerate(moving) if is_moving]
    if not moving_indices:
        return None

    all_xung = all(LUC_XUNG.get(di_chi_phai[i]) == di_chi_trai[i] for i in moving_indices)
    if all_xung:
        return "Phản Ngâm"

    all_same = all(di_chi_phai[i] == di_chi_trai[i] for i in moving_indices)
    if all_same:
        return "Phục Ngâm"

    return None
