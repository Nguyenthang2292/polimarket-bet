"""
Hào Strength Ranking System — phân tầng nguyệt → nhật → nội quẻ.

Output per hào phục vụ agent tiêu thụ. Không kết luận cát/hung — chỉ cung cấp
điểm số và flags để agent khác phán đoán.

Computation order (bắt buộc tuần tự):
    1. Base score (nguyệt kiến)
    2. Gate check → đánh dấu inert
    3. L2 delta (nhật thần, 12 stages, không vong, động/tĩnh/biến)
    4. l2_score = base + l2_delta [clamp 0..15]
    5. L3 delta (nội quẻ: nguyên/kị/cừu thần, phi/phục, hợp/xung/hình)
    6. final_score = clamp(l2_score + l3_delta, 0, 15)
    7. Tổng hợp modifier_flags + timing_signals

Score range: [0, 15] | None (inert)
    0  = nguyệt phá alive (có thể cứu bằng modifier)
    15 = cực vượng
    None = inert (không có lực gì)

Source references:
    13-suy-vuong-cua-hao.md          — base score (nguyệt kiến)
    14-nhat-than.md                  — L2 nhật thần
    15-khong-vong.md                 — L2 không vong
    16-thap-nhi-trang-thai-sinh-diet.md — L2 12 trạng thái
    17-sinh-khac-hao-dong-tinh.md    — L2 động/tĩnh/biến hào
    09-tien-thoai.md                 — L2 tiến/thoái thần
    10-nguyen-than.md                — L3 nguyên thần
    11-ky-than.md                    — L3 kị thần
    12-cuu-than.md                   — L3 cừu thần
    08-phi-phuc.md                   — L3 phi/phục
    18-luc-hop.md                    — L3 lục hợp
    19-tam-hop-cuc.md                — L3 tam hợp cục
    20-luc-xung.md                   — L3 lục xung
    21-tam-hinh.md                   — L3 tam hình
    22-phan-ngam-phuc-ngam.md        — L2/L3 phản/phục ngâm

Design spec: docs/superpowers/specs/2026-03-23-hao-strength-ranking-design.md

Knowledge files (RAG):
    01a-spine.md          — pipeline, schema, gate conditions, output, edge cases
    01b-l2-modifiers.md   — L2 modifier call signatures & delta values
    01c-l3-modifiers.md   — L3 modifier call signatures & delta values
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

from src.iching.core.tables import KHAC, LUC_HOP, LUC_XUNG, SINH, CHI_NGU_HANH

# ─── Score bounds ─────────────────────────────────────────────────────────────

_SCORE_MIN = 0
_SCORE_MAX = 15


def _clamp(score: int) -> int:
    return max(_SCORE_MIN, min(_SCORE_MAX, score))


# ─── Base score table: nguyệt kiến status ────────────────────────────────────
# Ref: 13-suy-vuong-cua-hao.md
#
# Mapping:
#   lam_nguyet : exact same chi as month                              → 10
#   vuong      : SINH[month_nh] == hao_nh  (month generates hào)     → 8
#   tuong      : month_nh == hao_nh, month_chi != hao_chi            → 6
#   nguyet_hop : LUC_HOP[month_chi] == hao_chi                       → 5
#   huu        : catch-all (no special relationship)                  → 3
#   tu         : KHAC[month_nh] == hao_nh  (month controls hào)      → 1
#   nguyet_pha : LUC_XUNG[month_chi] == hao_chi                      → 0

_NGUYET_BASE: dict[str, int] = {
    "lam_nguyet": 10,
    "vuong": 8,
    "tuong": 6,
    "nguyet_hop": 5,
    "huu": 3,
    "tu": 1,
    "nguyet_pha": 0,
}

# ─── 12 trạng thái sinh diệt ─────────────────────────────────────────────────
# Ref: 16-thap-nhi-trang-thai-sinh-diet.md
# Thổ dùng bảng Thủy trong lục hào truyền thống.

_SINH_DIET: dict[str, dict[str, str]] = {
    "moc": {
        "hoi": "truong_sinh", "ty": "moc_duc",    "suu": "quan_dai",
        "dan": "lam_quan",    "mao": "de_vuong",   "thin": "suy",
        "Tị": "benh",         "ngo": "tu_dia",     "mui": "mo",
        "than": "tuyet",      "dau": "thai",        "tuat": "duong",
    },
    "hoa": {
        "dan": "truong_sinh", "mao": "moc_duc",    "thin": "quan_dai",
        "Tị": "lam_quan",    "ngo": "de_vuong",   "mui": "suy",
        "than": "benh",       "dau": "tu_dia",     "tuat": "mo",
        "hoi": "tuyet",       "ty": "thai",         "suu": "duong",
    },
    "kim": {
        "Tị": "truong_sinh",  "ngo": "moc_duc",    "mui": "quan_dai",
        "than": "lam_quan",   "dau": "de_vuong",   "tuat": "suy",
        "hoi": "benh",        "ty": "tu_dia",      "suu": "mo",
        "dan": "tuyet",       "mao": "thai",        "thin": "duong",
    },
    "thuy": {
        "than": "truong_sinh", "dau": "moc_duc",   "tuat": "quan_dai",
        "hoi": "lam_quan",    "ty": "de_vuong",    "suu": "suy",
        "dan": "benh",         "mao": "tu_dia",    "thin": "mo",
        "Tị": "tuyet",        "ngo": "thai",        "mui": "duong",
    },
    "tho": {
        "than": "truong_sinh", "dau": "moc_duc",   "tuat": "quan_dai",
        "hoi": "lam_quan",    "ty": "de_vuong",    "suu": "suy",
        "dan": "benh",         "mao": "tu_dia",    "thin": "mo",
        "Tị": "tuyet",        "ngo": "thai",        "mui": "duong",
    },
}

# Sức mạnh stage — dùng để so sánh tiến/thoái thần
_STAGE_STRENGTH: dict[str, int] = {
    "de_vuong": 11, "lam_quan": 10, "truong_sinh": 9, "quan_dai": 8,
    "duong": 7,     "moc_duc": 6,   "thai": 5,        "suy": 4,
    "benh": 3,      "tu_dia": 2,    "mo": 1,          "tuyet": 0,
}

# ─── Tam hợp cục ─────────────────────────────────────────────────────────────
# Ref: 19-tam-hop-cuc.md

_TAM_HOP_CUC: list[frozenset[str]] = [
    frozenset({"dan", "ngo", "tuat"}),  # Hỏa cục
    frozenset({"hoi", "mao", "mui"}),   # Mộc cục
    frozenset({"Tị", "dau", "suu"}),    # Kim cục
    frozenset({"than", "ty", "thin"}),  # Thủy cục
]

# ─── Tam hình ────────────────────────────────────────────────────────────────
# Ref: 21-tam-hinh.md

_TAM_HINH: list[frozenset[str]] = [
    frozenset({"dan", "Tị", "than"}),  # Trì thế hình
    frozenset({"suu", "tuat", "mui"}), # Vô ân hình
    frozenset({"ty", "mao"}),          # Vô lễ hình
]
_TU_HINH: frozenset[str] = frozenset({"thin", "ngo", "dau", "hoi"})

# ─── Timing signal flags ──────────────────────────────────────────────────────
# Ref: design spec section 11

_TIMING_FLAG_SOURCES: frozenset[str] = frozenset({
    "tien_than", "thoai_than", "xuat_khong_pending", "xung_thuc",
    "nguyet_pha", "hop_tru", "am_dong", "nhat_pha", "phan_ngam",
})

# ─── Input / Output dataclasses ───────────────────────────────────────────────


@dataclass(frozen=True)
class HaoStrengthInput:
    """Input per hào — thông tin đủ để tính strength."""

    hao_id: str
    """'hao_1' .. 'hao_6'"""

    chi: str
    """Nạp chi của hào (vd: 'ty', 'dan', 'Tị', ...)"""

    is_dong: bool = False
    """Phát động (hào động)?"""

    bien_hao_chi: Optional[str] = None
    """Chi biến hào (chỉ khi is_dong=True)"""

    phuc_than_chi: Optional[str] = None
    """Chi phục thần ẩn dưới hào này (nếu có)"""


@dataclass(frozen=True)
class HexagramStrengthRequest:
    """Toàn bộ context quẻ cho việc tính hào strength."""

    haos: list[HaoStrengthInput]
    """Danh sách 6 hào (hao_1 .. hao_6)"""

    month_chi: str
    """Nguyệt lệnh (chi tháng âm lịch)"""

    day_chi: str
    """Nhật thần (chi ngày)"""

    tuan_khong_chis: list[str]
    """Hai chi đang trong tuần không"""

    dung_than_hao_id: Optional[str] = None
    """Hào đóng vai trò Dụng thần (vd: 'hao_3'). Cần để tính L3 tam giác lực."""

    dung_than_is_hidden: bool = False
    """True khi Dụng thần là phục thần (ẩn dưới phi thần). Khi đó dùng phi/phục rules."""

    xuat_khong_chis: list[str] = field(default_factory=list)
    """Chi sắp xuất không (cần caller cung cấp dựa trên ngày xuất tuần mới)"""


@dataclass(frozen=True)
class HaoStrengthResult:
    """Kết quả strength per hào — đầu ra cho agent tiêu thụ."""

    hao_id: str

    inert: bool
    """True = hào vô hiệu hoàn toàn (score = None)"""

    inert_reasons: Optional[list[str]]
    """Lý do inert: ['huu_tu', 'tuan_khong', 'bat_dong', 'no_external_support']"""

    nguyet_trang_thai: Optional[str]
    """Trạng thái nguyệt kiến: 'lam_nguyet'|'vuong'|'tuong'|'nguyet_hop'|'huu'|'tu'|'nguyet_pha'"""

    base: Optional[int]
    """Base score từ nguyệt kiến [0..10]"""

    l2_delta: Optional[int]
    """Delta từ layer 2 (absolute modifiers)"""

    l3_delta: Optional[int]
    """Delta từ layer 3 (relative modifiers nội quẻ)"""

    final_score: Optional[int]
    """Điểm cuối [0..15] | None nếu inert"""

    modifier_flags: list[str]
    """Tất cả flags điều kiện đã kích hoạt"""

    timing_signals: list[str]
    """Subset flags phục vụ agent ứng kỳ"""


# ─── V-S: Vượng Suy theo mùa ─────────────────────────────────────────────────
# Ref: 00-ngu-hanh.md → vuong_suy_by_season
# Tứ Quý (Thìn/Mùi/Tuất/Sửu) = Thổ vượng — dùng month_chi đã resolve qua eacal.

_CHI_TO_MUA: dict[str, str] = {
    "dan": "xuan",    "mao": "xuan",
    "Tị": "ha",       "ngo": "ha",
    "than": "thu",    "dau": "thu",
    "hoi": "dong",    "ty": "dong",
    "thin": "tu_quy", "mui": "tu_quy",
    "tuat": "tu_quy", "suu": "tu_quy",
}

_VUONG_SUY_MUA: dict[str, dict[str, str]] = {
    "xuan":   {"moc": "vuong", "hoa": "tuong", "thuy": "huu", "kim": "tu",   "tho": "tu_"},
    "ha":     {"hoa": "vuong", "tho": "tuong",  "moc": "huu",  "thuy": "tu",  "kim": "tu_"},
    "thu":    {"kim": "vuong", "thuy": "tuong", "tho": "huu",  "hoa": "tu",   "moc": "tu_"},
    "dong":   {"thuy":"vuong", "moc": "tuong",  "kim": "huu",  "tho": "tu",   "hoa": "tu_"},
    "tu_quy": {"tho": "vuong", "kim": "tuong",  "hoa": "huu",  "moc": "tu",  "thuy": "tu_"},
}


def get_vuong_suy(hao_chi: str, month_chi: str) -> str:
    """Tính Vượng Suy của hào theo nguyệt lệnh.

    Returns: 'vuong'|'tuong'|'huu'|'tu'|'tu_'
    Ref: 00-ngu-hanh.md → vuong_suy_by_season
    """
    mua = _CHI_TO_MUA[month_chi]
    ngu_hanh = CHI_NGU_HANH[hao_chi]
    return _VUONG_SUY_MUA[mua][ngu_hanh]


def get_sinh_diet_stage(hao_chi: str, at_chi: str) -> Optional[str]:
    """12 trạng thái sinh diệt của hào tại một chi (nhật hoặc nguyệt).

    Returns: 'truong_sinh'|'moc_duc'|'quan_dai'|'lam_quan'|'de_vuong'|'suy'|
             'benh'|'tu_dia'|'mo'|'tuyet'|'thai'|'duong'|None
    Ref: 16-thap-nhi-trang-thai-sinh-diet.md
    """
    return _sinh_diet_stage(hao_chi, at_chi)


# ─── Internal helpers ─────────────────────────────────────────────────────────


def _nh(chi: str) -> str:
    """Tra ngũ hành từ chi."""
    return CHI_NGU_HANH[chi]


def _get_nguyet_trang_thai(hao_chi: str, month_chi: str) -> str:
    """Tính trạng thái nguyệt kiến của hào.

    Thứ tự ưu tiên kiểm tra:
        nguyet_pha  > lam_nguyet > vuong > tuong > nguyet_hop > tu > huu
    """
    if LUC_XUNG.get(month_chi) == hao_chi:
        return "nguyet_pha"
    if hao_chi == month_chi:
        return "lam_nguyet"
    month_nh = _nh(month_chi)
    hao_nh = _nh(hao_chi)
    if SINH.get(month_nh) == hao_nh:
        return "vuong"
    if month_nh == hao_nh:
        return "tuong"
    if LUC_HOP.get(month_chi) == hao_chi:
        return "nguyet_hop"
    if KHAC.get(month_nh) == hao_nh:
        return "tu"
    return "huu"


def _sinh_diet_stage(hao_chi: str, at_chi: str) -> Optional[str]:
    """Stage 12 sinh diệt của hào tại một chi (nhật hoặc nguyệt)."""
    return _SINH_DIET.get(_nh(hao_chi), {}).get(at_chi)


def _in_tam_hinh(chi: str, all_chis: set[str]) -> bool:
    """Kiểm tra hào có nằm trong thế tam hình không."""
    for group in _TAM_HINH:
        if chi in group and len(group & all_chis) >= 2:
            return True
    if chi in _TU_HINH and chi in all_chis:
        return True
    return False


# ─── Gate check (Step 2) ──────────────────────────────────────────────────────


def _is_inert(
    hao: HaoStrengthInput,
    nguyet_trang_thai: str,
    tuan_khong_chis: list[str],
    day_chi: str,
    dong_hao_nhs: list[str],
) -> tuple[bool, list[str]]:
    """Kiểm tra hào có bị inert không.

    Inert khi TẤT CẢ đồng thời:
        (1) hưu/tù theo nguyệt
        (2) bất động (không phát động, không ám động)
        (3) đang trong tuần không
        (4) không có ngoại lực (nhật không sinh, hào động không sinh)
    """
    reasons: list[str] = []

    if nguyet_trang_thai not in ("huu", "tu"):
        return False, []
    reasons.append("huu_tu")

    if hao.is_dong:
        return False, []
    reasons.append("bat_dong")

    if hao.chi not in tuan_khong_chis:
        return False, []
    reasons.append("tuan_khong")

    hao_nh = _nh(hao.chi)
    day_nh = _nh(day_chi)
    nhat_sinh = SINH.get(day_nh) == hao_nh
    dong_sinh = any(SINH.get(nh) == hao_nh for nh in dong_hao_nhs)

    if nhat_sinh or dong_sinh:
        return False, []
    reasons.append("no_external_support")

    return True, reasons


# ─── Layer 2 computation (Step 3) ─────────────────────────────────────────────


def _compute_l2(
    hao: HaoStrengthInput,
    base: int,
    nguyet_trang_thai: str,
    all_hao_chis: list[str],
    dong_hao_chis: list[str],
    month_chi: str,
    day_chi: str,
    tuan_khong_chis: list[str],
    xuat_khong_chis: list[str],
) -> tuple[int, list[str]]:
    """Layer 2: absolute modifiers độc lập từng hào.

    Returns (delta, flags).
    """
    delta = 0
    flags: list[str] = []

    hao_nh = _nh(hao.chi)
    day_nh = _nh(day_chi)
    month_nh = _nh(month_chi)

    # ── 8A. Nhật Thần ─────────────────────────────────────────────────────────
    nhat_sinh = SINH.get(day_nh) == hao_nh
    nhat_ty_hoa = day_chi == hao.chi
    nhat_khac_huu_tu = KHAC.get(day_nh) == hao_nh and nguyet_trang_thai in ("huu", "tu")
    nhat_xung = LUC_XUNG.get(day_chi) == hao.chi
    nhat_hop = LUC_HOP.get(day_chi) == hao.chi

    nguyet_xung_hao = LUC_XUNG.get(month_chi) == hao.chi
    nguyet_hop_hao = LUC_HOP.get(month_chi) == hao.chi
    bi_hao_xung = any(LUC_XUNG.get(c) == hao.chi for c in all_hao_chis if c != hao.chi)
    bi_hao_hop = any(LUC_HOP.get(c) == hao.chi for c in all_hao_chis if c != hao.chi)

    if nhat_sinh:
        delta += 2
    if nhat_ty_hoa:
        delta += 2
    if nhat_khac_huu_tu:
        delta -= 3

    # Ám động / Nhật phá (ref: 17-sinh-khac-hao-dong-tinh.md, 14-nhat-than.md)
    if not hao.is_dong and nhat_xung:
        is_huu_tu = nguyet_trang_thai in ("huu", "tu")
        month_khac_hao = KHAC.get(month_nh) == hao_nh

        if is_huu_tu and month_khac_hao:
            # Nhật phá: hưu tù + nguyệt khắc + nhật xung
            delta -= 4
            flags.append("nhat_pha")
        else:
            # Kiểm tra 5 điều kiện ám động (ref: 17-sinh-khac-hao-dong-tinh.md)
            cond1 = nguyet_trang_thai == "lam_nguyet"
            cond2 = nguyet_trang_thai in ("vuong", "tuong")
            cond3 = any(SINH.get(_nh(c)) == hao_nh for c in dong_hao_chis if c != hao.chi)
            cond4 = nguyet_hop_hao
            cond5 = _sinh_diet_stage(hao.chi, month_chi) == "truong_sinh"

            if any([cond1, cond2, cond3, cond4, cond5]):
                delta += 3
                flags.append("am_dong")

    # Xung thực: tuần không + nhật xung → thực không
    if hao.chi in tuan_khong_chis and nhat_xung:
        delta += 2
        flags.append("xung_thuc")

    # Hợp trụ: đang xung + nhật hợp → bị "trói"
    if (nguyet_xung_hao or bi_hao_xung) and nhat_hop:
        delta -= 1
        flags.append("hop_tru")

    # Xung khai: đang hợp + nhật xung → được mở
    if (nguyet_hop_hao or bi_hao_hop) and nhat_xung:
        delta += 1
        flags.append("xung_khai")

    # ── 8B. 12 Trạng Thái Sinh Diệt ──────────────────────────────────────────
    # Chỉ 4 stage có cat_hung_weight cao tham gia score. Còn lại chỉ flag tượng.
    stage_at_day = _sinh_diet_stage(hao.chi, day_chi)
    stage_at_month = _sinh_diet_stage(hao.chi, month_chi)

    # truong_sinh / de_vuong: +2 nếu đạt tại nhật hoặc nguyệt
    if stage_at_day in ("truong_sinh", "de_vuong") or stage_at_month in ("truong_sinh", "de_vuong"):
        active_stage = stage_at_day if stage_at_day in ("truong_sinh", "de_vuong") else stage_at_month
        delta += 2
        if active_stage is not None:
            flags.append(active_stage)

    # Nhập mộ (mo): -3 nếu hưu tù; 0 nếu vượng/tướng
    if stage_at_day == "mo" or stage_at_month == "mo":
        if nguyet_trang_thai in ("huu", "tu") and nguyet_trang_thai != "nguyet_pha":
            delta -= 3
            flags.append("nhap_mo_hung")
        else:
            flags.append("nhap_mo_neutral")

    # Tuyệt: -3 vô khí
    if stage_at_day == "tuyet" or stage_at_month == "tuyet":
        delta -= 3
        flags.append("tuyet_hung")

    # Tử địa: -3 nếu phát động đơn độc (không có hào sinh trợ)
    if (stage_at_day == "tu_dia" or stage_at_month == "tu_dia") and hao.is_dong:
        has_support = any(SINH.get(_nh(c)) == hao_nh for c in all_hao_chis if c != hao.chi)
        if not has_support:
            delta -= 3
            flags.append("tu_dia")

    # ── 8C. Không Vong ────────────────────────────────────────────────────────
    in_tuan_khong = hao.chi in tuan_khong_chis

    if in_tuan_khong:
        if hao.is_dong:
            flags.append("tuan_khong_dong")
            # delta = 0: tuần không + phát động → trung tính
        else:
            # vượng/tướng: mất 1; hưu/tù → đã bắt ở gate
            if nguyet_trang_thai in ("lam_nguyet", "vuong", "tuong", "nguyet_hop"):
                delta -= 1
                flags.append("tuan_khong_vuong")

    if hao.chi in xuat_khong_chis:
        delta += 1
        flags.append("xuat_khong_pending")

    # ── 8D. Động / Tĩnh / Biến Hào ───────────────────────────────────────────
    if hao.is_dong:
        delta += 2
        flags.append("dong")

        if hao.bien_hao_chi:
            bien_nh = _nh(hao.bien_hao_chi)

            # Hồi đầu sinh: biến hào sinh lại hào động
            if SINH.get(bien_nh) == hao_nh:
                delta += 2
                flags.append("hoi_dau_sinh")
            # Hồi đầu khắc: biến hào khắc lại hào động
            elif KHAC.get(bien_nh) == hao_nh:
                delta -= 3
                flags.append("hoi_dau_khac")

            # Tiến thần / Thoái thần (ref: 09-tien-thoai.md)
            # So sánh stage strength của hào gốc vs biến hào tại nguyệt
            stage_hao = _sinh_diet_stage(hao.chi, month_chi)
            stage_bien = _sinh_diet_stage(hao.bien_hao_chi, month_chi)
            if stage_hao and stage_bien:
                str_hao = _STAGE_STRENGTH.get(stage_hao, 0)
                str_bien = _STAGE_STRENGTH.get(stage_bien, 0)
                if str_bien > str_hao:
                    delta += 1
                    flags.append("tien_than")
                elif str_bien < str_hao:
                    delta -= 2
                    flags.append("thoai_than")

            # Phản ngâm: biến hào xung hào gốc (ref: 22-phan-ngam-phuc-ngam.md)
            if LUC_XUNG.get(hao.bien_hao_chi) == hao.chi:
                delta -= 2
                flags.append("phan_ngam")
            # Phục ngâm: biến hào là chính nó
            elif hao.bien_hao_chi == hao.chi:
                delta -= 1
                flags.append("phuc_ngam")

    return delta, flags


# ─── Layer 3 computation (Step 5) ─────────────────────────────────────────────


def _compute_l3(
    target: HaoStrengthInput,
    all_haos: list[HaoStrengthInput],
    l2_scores: dict[str, int],
    l2_flags: dict[str, list[str]],
    dung_than_hao_id: Optional[str],
    dung_than_is_hidden: bool,
    month_chi: str,
) -> tuple[int, list[str]]:
    """Layer 3: relative modifiers (nội quẻ).

    Điều kiện chạy L3: source hào phải có l2_score >= 2.
    Returns (delta, flags).
    """
    delta = 0
    flags: list[str] = []

    hao_id = target.hao_id
    hao_nh = _nh(target.chi)
    all_chis = {h.chi for h in all_haos}

    # ── 9A. Tam Giác Lực (ref: 10-nguyen-than.md, 11-ky-than.md, 12-cuu-than.md)
    if not dung_than_is_hidden and dung_than_hao_id:
        dung_hao = next((h for h in all_haos if h.hao_id == dung_than_hao_id), None)

        if dung_hao:
            dung_nh = _nh(dung_hao.chi)
            # nguyen_than: SINH[nguyen_nh] == dung_nh
            nguyen_nh = next((nh for nh in ["thuy", "moc", "hoa", "tho", "kim"]
                              if SINH.get(nh) == dung_nh), None)
            # ky_than: KHAC[ky_nh] == dung_nh
            ky_nh = next((nh for nh in ["thuy", "moc", "hoa", "tho", "kim"]
                          if KHAC.get(nh) == dung_nh), None)

            for source in all_haos:
                if source.hao_id == hao_id:
                    continue
                src_l2 = l2_scores.get(source.hao_id, 0)
                if src_l2 < 2:
                    continue  # Nguyên thần hưu tù không sinh được

                src_nh = _nh(source.chi)
                src_flags = l2_flags.get(source.hao_id, [])

                # Target = Dụng thần: nhận sinh từ Nguyên thần
                if hao_id == dung_than_hao_id and src_nh == nguyen_nh:
                    if "hoi_dau_sinh" in src_flags:
                        delta += 3
                        flags.append("nguyen_than_hoi_dau_sinh")
                    elif "hop_tru" in src_flags:
                        flags.append("nguyen_than_bi_hop")
                        # delta = 0: bị trói, chưa sinh được
                    else:
                        delta += 2
                        flags.append("nguyen_than_active")

                # Target = Dụng thần: bị Kị thần khắc
                if hao_id == dung_than_hao_id and src_nh == ky_nh:
                    if source.is_dong:
                        delta -= 3
                        flags.append("ky_than_active")
                    else:
                        delta -= 1
                        flags.append("ky_than_huu_tu")

                # Cừu thần: sinh cho Kị thần → gián tiếp hại Dụng thần
                # Ref: 12-cuu-than.md — dual impact
                if hao_id == dung_than_hao_id:
                    is_cuu_sinh_ky = ky_nh and SINH.get(src_nh) == ky_nh
                    is_cuu_khac_nguyen = nguyen_nh and KHAC.get(src_nh) == nguyen_nh
                    if is_cuu_sinh_ky:
                        delta -= 1
                        flags.append("cuu_than_sinh_ky")
                    if is_cuu_khac_nguyen:
                        delta -= 1
                        flags.append("cuu_than_khac_nguyen")

    # ── 9B. Phi Thần / Phục Thần (ref: 08-phi-phuc.md) ───────────────────────
    # Chỉ áp dụng khi dụng thần là phục thần (ẩn)
    if dung_than_is_hidden:
        # Xác định phi thần (hào đang ngồi trên vị phục thần dụng thần)
        phi_hao = next((h for h in all_haos if h.phuc_than_chi is not None), None)
        if phi_hao and hao_id == phi_hao.hao_id and phi_hao.phuc_than_chi:
            phuc_chi = phi_hao.phuc_than_chi  # chi của phục thần (dụng thần)
            phi_chi = phi_hao.chi              # chi của phi thần (đang che phủ)
            phuc_nh = _nh(phuc_chi)
            phi_nh = _nh(phi_chi)
            phi_l2 = l2_scores.get(phi_hao.hao_id, 0)

            phi_nguyet = _get_nguyet_trang_thai(phi_chi, month_chi)
            phi_huu_tu = phi_nguyet in ("huu", "tu")
            phi_bi_xung = any(LUC_XUNG.get(h.chi) == phi_chi for h in all_haos if h.hao_id != hao_id)
            phi_bi_pha = LUC_XUNG.get(month_chi) == phi_chi

            # phi sinh phục (tiết khí phục)
            if SINH.get(phi_nh) == phuc_nh:
                delta -= 1
                flags.append("phi_sinh_phuc")
            # phục khắc phi (phá thế che)
            elif KHAC.get(phuc_nh) == phi_nh:
                delta += 2
                flags.append("phuc_khac_phi")
            # phục sinh phi (phục bị tiết)
            elif SINH.get(phuc_nh) == phi_nh:
                delta -= 2
                flags.append("phuc_sinh_phi")
            # phi khắc phục
            elif KHAC.get(phi_nh) == phuc_nh:
                delta -= 3
                flags.append("phi_khac_phuc")

            # Phi hưu tù hoặc bị xung/phá → giảm áp chế phục
            if phi_huu_tu or phi_bi_xung or phi_bi_pha:
                delta += 1
                flags.append("phi_yeu_giam_ap")

    # ── 9C. Lục Hợp / Lục Xung / Tam Hợp Cục / Tam Hình ────────────────────

    # Lục hợp nội quẻ (ref: 18-luc-hop.md)
    for other in all_haos:
        if other.hao_id == hao_id:
            continue
        if LUC_HOP.get(other.chi) == target.chi:
            other_l2 = l2_scores.get(other.hao_id, 0)
            # Cả hai hào active (+1 mỗi hào)
            if other_l2 > 0:
                delta += 1
                flags.append("hao_hop")
            # Hào động bị hào khác hợp (dong_bi_hop)
            if target.is_dong and other_l2 > 0:
                delta -= 2
                flags.append("dong_bi_hop")

    # Lục xung nội quẻ (ref: 20-luc-xung.md)
    for other in all_haos:
        if other.hao_id == hao_id:
            continue
        if LUC_XUNG.get(other.chi) == target.chi:
            # ±1 tùy Dụng/Kị: Dụng thần được xung → có thể tốt (ứng kỳ)
            # Ở đây chỉ flag và ±1 tùy role
            is_dung_than = hao_id == dung_than_hao_id
            delta += 1 if is_dung_than else -1
            flags.append("luc_xung_noi")

    # Tam hợp cục (ref: 19-tam-hop-cuc.md)
    for cuc in _TAM_HOP_CUC:
        if target.chi in cuc:
            active_in_cuc = sum(1 for h in all_haos if h.chi in cuc)
            if active_in_cuc >= 3:
                delta += 3
                flags.append("tam_hop_cuc")
                break

    # Tam hình (ref: 21-tam-hinh.md)
    if _in_tam_hinh(target.chi, all_chis):
        delta -= 1
        flags.append("tam_hinh")

    # Phản ngâm lên Dụng thần (ref: 22-phan-ngam-phuc-ngam.md)
    if dung_than_hao_id and hao_id != dung_than_hao_id:
        if target.is_dong and target.bien_hao_chi:
            dung_hao = next((h for h in all_haos if h.hao_id == dung_than_hao_id), None)
            if dung_hao and LUC_XUNG.get(target.bien_hao_chi) == dung_hao.chi:
                delta -= 2
                flags.append("phan_ngam_critical")

    return delta, flags


# ─── Public API ───────────────────────────────────────────────────────────────


def rank_hao_strength(request: HexagramStrengthRequest) -> list[HaoStrengthResult]:
    """Tính strength score cho tất cả hào trong quẻ.

    Follows design spec 7-step sequential computation:
        Step 1: Base score (nguyệt kiến) cho tất cả hào
        Step 2: Gate check → inert
        Step 3: L2 delta (absolute modifiers)
        Step 4: l2_score = clamp(base + l2_delta)
        Step 5: L3 delta (nội quẻ, dùng l2_score đã ổn định)
        Step 6: final_score = clamp(l2_score + l3_delta)
        Step 7: modifier_flags + timing_signals

    Args:
        request: HexagramStrengthRequest — đầy đủ context quẻ.

    Returns:
        list[HaoStrengthResult] — một phần tử per hào, thứ tự giữ nguyên.
    """
    haos = request.haos
    month_chi = request.month_chi
    day_chi = request.day_chi
    tuan_khong_chis = request.tuan_khong_chis
    xuat_khong_chis = request.xuat_khong_chis

    all_hao_chis = [h.chi for h in haos]
    dong_hao_chis = [h.chi for h in haos if h.is_dong]
    dong_hao_nhs = [_nh(c) for c in dong_hao_chis]

    # ── Step 1: Base score ────────────────────────────────────────────────────
    nguyet_states: dict[str, str] = {
        h.hao_id: _get_nguyet_trang_thai(h.chi, month_chi) for h in haos
    }
    base_scores: dict[str, int] = {
        h.hao_id: _NGUYET_BASE[nguyet_states[h.hao_id]] for h in haos
    }

    # ── Step 2: Gate check ────────────────────────────────────────────────────
    inert_map: dict[str, tuple[bool, list[str]]] = {}
    for h in haos:
        is_i, reasons = _is_inert(
            h,
            nguyet_states[h.hao_id],
            tuan_khong_chis,
            day_chi,
            dong_hao_nhs,
        )
        inert_map[h.hao_id] = (is_i, reasons)

    # ── Step 3: L2 delta ──────────────────────────────────────────────────────
    l2_deltas: dict[str, int] = {}
    l2_flags_map: dict[str, list[str]] = {}

    for h in haos:
        if inert_map[h.hao_id][0]:
            l2_deltas[h.hao_id] = 0
            l2_flags_map[h.hao_id] = []
            continue

        d, fl = _compute_l2(
            h,
            base_scores[h.hao_id],
            nguyet_states[h.hao_id],
            all_hao_chis,
            dong_hao_chis,
            month_chi,
            day_chi,
            tuan_khong_chis,
            xuat_khong_chis,
        )
        l2_deltas[h.hao_id] = d
        l2_flags_map[h.hao_id] = fl

    # ── Step 4: l2_score ──────────────────────────────────────────────────────
    l2_scores: dict[str, int] = {
        h.hao_id: _clamp(base_scores[h.hao_id] + l2_deltas[h.hao_id])
        for h in haos
    }

    # ── Step 5 & 6: L3 delta + final_score ───────────────────────────────────
    l3_deltas: dict[str, int] = {}
    l3_flags_map: dict[str, list[str]] = {}

    for h in haos:
        if inert_map[h.hao_id][0]:
            l3_deltas[h.hao_id] = 0
            l3_flags_map[h.hao_id] = []
            continue

        d, fl = _compute_l3(
            h,
            haos,
            l2_scores,
            l2_flags_map,
            request.dung_than_hao_id,
            request.dung_than_is_hidden,
            month_chi,
        )
        l3_deltas[h.hao_id] = d
        l3_flags_map[h.hao_id] = fl

    final_scores: dict[str, Optional[int]] = {}
    for h in haos:
        if inert_map[h.hao_id][0]:
            final_scores[h.hao_id] = None
        else:
            final_scores[h.hao_id] = _clamp(l2_scores[h.hao_id] + l3_deltas[h.hao_id])

    # ── Step 7: Assemble results ──────────────────────────────────────────────
    results: list[HaoStrengthResult] = []

    for h in haos:
        is_i, reasons = inert_map[h.hao_id]
        all_flags = l2_flags_map[h.hao_id] + l3_flags_map[h.hao_id]

        # Add nguyet_pha to flags if applicable (used as timing signal)
        if nguyet_states[h.hao_id] == "nguyet_pha" and "nguyet_pha" not in all_flags:
            all_flags = ["nguyet_pha"] + all_flags

        timing = [f for f in all_flags if f in _TIMING_FLAG_SOURCES]

        results.append(HaoStrengthResult(
            hao_id=h.hao_id,
            inert=is_i,
            inert_reasons=reasons if is_i else None,
            nguyet_trang_thai=nguyet_states[h.hao_id] if not is_i else None,
            base=base_scores[h.hao_id] if not is_i else None,
            l2_delta=l2_deltas[h.hao_id] if not is_i else None,
            l3_delta=l3_deltas[h.hao_id] if not is_i else None,
            final_score=final_scores[h.hao_id],
            modifier_flags=all_flags,
            timing_signals=timing,
        ))

    return results
