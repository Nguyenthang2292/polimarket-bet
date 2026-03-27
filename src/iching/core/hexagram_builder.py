"""
Offline hexagram builder for Luc Hao.
"""

from __future__ import annotations

from dataclasses import dataclass

from src.iching.core import analysis
from src.iching.core.data_models import HaoInfo, IChingResult
from src.iching.core.hao_strength import get_sinh_diet_stage, get_vuong_suy
from src.iching.core.luc_hao_signals import build_structured_luc_hao_signals
from src.iching.core.tables import (
    BITS_TO_TRIGRAM,
    CHI_DISPLAY,
    CHI_NGU_HANH,
    KHAC,
    LUC_THAN_CYCLE,
    LUC_THAN_OFFSET,
    NAP_CHI,
    NGU_HANH_DISPLAY,
    SINH,
    THE_UNG,
    THIEN_CAN,
    TRIGRAM_BITS,
    TRIGRAM_NGU_HANH,
)


@dataclass
class HexagramInput:
    lines: list[int]  # 6 items, index 0 = hao 1 (bottom)
    moving: list[bool]
    nhat_can: str
    nhat_chi: str
    nguyet_chi: str


def _validate(inp: HexagramInput) -> None:
    if len(inp.lines) != 6 or any(v not in (0, 1) for v in inp.lines):
        raise ValueError("lines must contain exactly 6 entries in {0,1}")
    if len(inp.moving) != 6:
        raise ValueError("moving must contain exactly 6 entries")
    if inp.nhat_can not in LUC_THAN_OFFSET:
        raise ValueError(f"Unsupported day stem: {inp.nhat_can!r}")
    if inp.nhat_chi not in CHI_NGU_HANH:
        raise ValueError(f"Unsupported day branch: {inp.nhat_chi!r}")
    if inp.nguyet_chi not in CHI_NGU_HANH:
        raise ValueError(f"Unsupported month branch: {inp.nguyet_chi!r}")


def _flip_lines(lines: list[int], indexes: list[int]) -> list[int]:
    out = lines.copy()
    for idx in indexes:
        out[idx] = 1 - out[idx]
    return out


def _pure_hexagram_lines(trigram: str) -> list[int]:
    bits = TRIGRAM_BITS[trigram]
    lower = [bits & 1, (bits >> 1) & 1, (bits >> 2) & 1]
    return lower + lower.copy()


def _build_palace_sequence(trigram: str) -> list[list[int]]:
    pure = _pure_hexagram_lines(trigram)
    pos0 = pure
    pos1 = _flip_lines(pure, [0])
    pos2 = _flip_lines(pure, [0, 1])
    pos3 = _flip_lines(pure, [0, 1, 2])
    pos4 = _flip_lines(pure, [0, 1, 2, 3])
    pos5 = _flip_lines(pure, [0, 1, 2, 3, 4])

    pos6 = pos5.copy()
    pos6[3] = 1 - pos6[3]

    pos7 = pos6.copy()
    pos7[0:3] = pure[0:3]

    return [pos0, pos1, pos2, pos3, pos4, pos5, pos6, pos7]


def _find_palace_position(lines: list[int]) -> tuple[str, int]:
    for trigram in TRIGRAM_BITS:
        sequence = _build_palace_sequence(trigram)
        for pos, pattern in enumerate(sequence):
            if pattern == lines:
                return trigram, pos
    raise ValueError(f"Unable to determine palace position for lines={lines!r}")


def _calc_luc_than(cung_nh: str, hao_nh: str) -> str:
    if hao_nh == cung_nh:
        return "Huynh Đệ"
    if SINH.get(hao_nh) == cung_nh:
        return "Phụ Mẫu"
    if SINH.get(cung_nh) == hao_nh:
        return "Tử Tôn"
    if KHAC.get(cung_nh) == hao_nh:
        return "Thê Tài"
    if KHAC.get(hao_nh) == cung_nh:
        return "Quan Quỷ"
    raise ValueError(f"Unable to determine Luc than for cung={cung_nh}, hao={hao_nh}")


def _can_chi_str(can: str, chi: str) -> str:
    ngu_hanh = CHI_NGU_HANH[chi]
    return f"{CHI_DISPLAY[chi]}-{NGU_HANH_DISPLAY[ngu_hanh]}"


def build(inp: HexagramInput) -> IChingResult:
    _validate(inp)

    lower_bits = (inp.lines[2] << 2) | (inp.lines[1] << 1) | inp.lines[0]
    upper_bits = (inp.lines[5] << 2) | (inp.lines[4] << 1) | inp.lines[3]
    lower_tg = BITS_TO_TRIGRAM[lower_bits]
    upper_tg = BITS_TO_TRIGRAM[upper_bits]

    palace_tg, palace_pos = _find_palace_position(inp.lines)

    di_chi = NAP_CHI[lower_tg][:3] + NAP_CHI[upper_tg][3:]
    can_noi = THIEN_CAN[lower_tg][0]
    can_ngoai = THIEN_CAN[upper_tg][1]
    thien_can = [can_noi, can_noi, can_noi, can_ngoai, can_ngoai, can_ngoai]

    the_hao, ung_hao = THE_UNG[palace_pos]

    cung_ngu_hanh = TRIGRAM_NGU_HANH[palace_tg]
    luc_than_list = [_calc_luc_than(cung_ngu_hanh, CHI_NGU_HANH[chi]) for chi in di_chi]

    offset = LUC_THAN_OFFSET[inp.nhat_can]
    luc_thu_list = [LUC_THAN_CYCLE[(i + offset) % 6] for i in range(6)]

    # ── Phục Thần: tính từ Quẻ Thuần (Thủ Quái) của cung ────────────
    di_chi_pure = NAP_CHI[palace_tg]
    thien_can_pure = [THIEN_CAN[palace_tg][0]] * 3 + [THIEN_CAN[palace_tg][1]] * 3
    luc_than_pure = [_calc_luc_than(cung_ngu_hanh, CHI_NGU_HANH[c]) for c in di_chi_pure]
    present_lt = set(luc_than_list)
    phuc_than_map: dict[int, str] = {}
    for pos, lt in enumerate(luc_than_pure):
        if lt not in present_lt and pos not in phuc_than_map:
            lt_abbr = lt.split()[0]  # "Tử Tôn" → "Tử", "Thê Tài" → "Thê", v.v.
            phuc_than_map[pos] = f"{lt_abbr}-{CHI_DISPLAY[di_chi_pure[pos]]}"

    que_phai = [
        HaoInfo(
            hao=i + 1,
            luc_than=luc_than_list[i],
            can_chi=_can_chi_str(thien_can[i], di_chi[i]),
            luc_thu=luc_thu_list[i],
            is_dong=inp.moving[i],
            phuc_than=phuc_than_map.get(i),
            vuong_suy=get_vuong_suy(di_chi[i], inp.nguyet_chi),
            ts_ngay=get_sinh_diet_stage(di_chi[i], inp.nhat_chi),
            ts_thang=get_sinh_diet_stage(di_chi[i], inp.nguyet_chi),
        )
        for i in range(6)
    ]

    bien_lines = [1 - v if inp.moving[i] else v for i, v in enumerate(inp.lines)]

    bien_lower_bits = (bien_lines[2] << 2) | (bien_lines[1] << 1) | bien_lines[0]
    bien_upper_bits = (bien_lines[5] << 2) | (bien_lines[4] << 1) | bien_lines[3]
    bien_lower_tg = BITS_TO_TRIGRAM[bien_lower_bits]
    bien_upper_tg = BITS_TO_TRIGRAM[bien_upper_bits]

    bien_di_chi = NAP_CHI[bien_lower_tg][:3] + NAP_CHI[bien_upper_tg][3:]
    bien_can_noi = THIEN_CAN[bien_lower_tg][0]
    bien_can_ngoai = THIEN_CAN[bien_upper_tg][1]
    bien_can = [bien_can_noi] * 3 + [bien_can_ngoai] * 3

    bien_luc_than = [_calc_luc_than(cung_ngu_hanh, CHI_NGU_HANH[chi]) for chi in bien_di_chi]
    _, bien_palace_pos = _find_palace_position(bien_lines)

    tk_set = analysis.calc_tuan_khong(inp.nhat_can, inp.nhat_chi)
    tk_list = [i + 1 for i, chi in enumerate(di_chi) if chi in tk_set] or None
    bien_tk_list = [i + 1 for i, chi in enumerate(bien_di_chi) if chi in tk_set] or None

    que_phai_cung = analysis.cung_label(palace_pos)
    que_trai_cung = analysis.cung_label(bien_palace_pos)
    que_phai_xung = "Lục Xung" if analysis.is_luc_xung(di_chi) else None
    que_trai_xung = "Lục Xung" if analysis.is_luc_xung(bien_di_chi) else None
    que_phai_hop = "Lục Hợp" if analysis.is_luc_hop(di_chi) else None
    que_trai_hop = "Lục Hợp" if analysis.is_luc_hop(bien_di_chi) else None
    ngan = analysis.calc_ngan_label(
        inp.moving, di_chi, bien_di_chi,
        lower_tg, upper_tg, bien_lower_tg, bien_upper_tg,
    )
    structured_signals = build_structured_luc_hao_signals(
        di_chi_6=di_chi,
        bien_di_chi_6=bien_di_chi,
        moving=inp.moving,
        nhat_chi=inp.nhat_chi,
        nguyet_chi=inp.nguyet_chi,
        ngan_label=ngan,
    )

    que_trai = [
        HaoInfo(
            hao=i + 1,
            luc_than=bien_luc_than[i],
            can_chi=_can_chi_str(bien_can[i], bien_di_chi[i]),
            luc_thu=luc_thu_list[i],
            is_dong=inp.moving[i],
            phuc_than=None,
            vuong_suy=get_vuong_suy(bien_di_chi[i], inp.nguyet_chi),
            ts_ngay=get_sinh_diet_stage(bien_di_chi[i], inp.nhat_chi),
            ts_thang=get_sinh_diet_stage(bien_di_chi[i], inp.nguyet_chi),
        )
        for i in range(6)
    ]

    nhat_ngu_hanh = CHI_NGU_HANH[inp.nhat_chi]
    nhat_than_full = f"{CHI_DISPLAY[inp.nhat_chi]}-{NGU_HANH_DISPLAY[nhat_ngu_hanh]}"
    nguyet_ngu_hanh = CHI_NGU_HANH[inp.nguyet_chi]
    nguyet_lenh_str = f"{CHI_DISPLAY[inp.nguyet_chi]}-{NGU_HANH_DISPLAY[nguyet_ngu_hanh]}"

    return IChingResult(
        nhat_than=nhat_than_full,
        nguyet_lenh=nguyet_lenh_str,
        que_trai=que_trai,
        que_phai=que_phai,
        the_vi_tri=the_hao,
        ung_vi_tri=ung_hao,
        tk_vi_tri=tk_list,
        tk_vi_tri_trai=bien_tk_list,
        que_phai_cung_label=que_phai_cung,
        que_trai_cung_label=que_trai_cung,
        que_phai_xung_label=que_phai_xung,
        que_trai_xung_label=que_trai_xung,
        que_phai_hop_label=que_phai_hop,
        que_trai_hop_label=que_trai_hop,
        ngan_label=ngan,
        structured_signals=structured_signals,
    )
