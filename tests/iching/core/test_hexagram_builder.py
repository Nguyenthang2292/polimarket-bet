from __future__ import annotations

from src.iching.core.hexagram_builder import HexagramInput, _calc_luc_than, build

_KIEN_THUAN = HexagramInput(
    lines=[1, 1, 1, 1, 1, 1],
    moving=[False] * 6,
    nhat_can="giap",
    nhat_chi="ty",
    nguyet_chi="dan",
)


def test_luc_than_huynh_de() -> None:
    assert _calc_luc_than("kim", "kim") == "Huynh Đệ"


def test_luc_than_phu_mau_hao_sinh_cung() -> None:
    assert _calc_luc_than("thuy", "kim") == "Phụ Mẫu"


def test_luc_than_quan_quy() -> None:
    assert _calc_luc_than("kim", "hoa") == "Quan Quỷ"


def test_build_kien_thuan_the_ung() -> None:
    result = build(
        HexagramInput(
            lines=[1, 1, 1, 1, 1, 1],
            moving=[False] * 6,
            nhat_can="giap",
            nhat_chi="ty",
            nguyet_chi="dan",
        )
    )
    assert result.the_vi_tri == 6
    assert result.ung_vi_tri == 3


def test_build_kien_thuan_nap_chi_hao1() -> None:
    result = build(
        HexagramInput(
            lines=[1, 1, 1, 1, 1, 1],
            moving=[False] * 6,
            nhat_can="giap",
            nhat_chi="ty",
            nguyet_chi="dan",
        )
    )
    assert "Tý" in result.que_phai[0].can_chi


def test_luc_than_shen_giap_day() -> None:
    result = build(
        HexagramInput(
            lines=[1, 1, 1, 1, 1, 1],
            moving=[False] * 6,
            nhat_can="giap",
            nhat_chi="ty",
            nguyet_chi="dan",
        )
    )
    assert result.que_phai[0].luc_thu == "Thanh Long"
    assert result.que_phai[5].luc_thu == "Huyền Vũ"


def test_build_tk_vi_tri_giap_ty() -> None:
    result = build(_KIEN_THUAN)
    assert result.tk_vi_tri is not None
    assert 6 in result.tk_vi_tri


def test_build_que_phai_cung_label_none_for_thuan() -> None:
    result = build(_KIEN_THUAN)
    assert result.que_phai_cung_label is None


def test_build_que_trai_luc_thu_populated() -> None:
    result = build(
        HexagramInput(
            lines=[1, 1, 1, 1, 1, 0],
            moving=[False, False, False, False, False, True],
            nhat_can="giap",
            nhat_chi="ty",
            nguyet_chi="dan",
        )
    )
    for hao in result.que_trai:
        assert hao.luc_thu is not None, f"que_trai hao {hao.hao} luc_thu is None"


def test_build_populates_structured_signals() -> None:
    result = build(_KIEN_THUAN)
    assert result.structured_signals is not None
    assert result.structured_signals.get("schema_version") == "1.0.0"
    assert "signals" in result.structured_signals
