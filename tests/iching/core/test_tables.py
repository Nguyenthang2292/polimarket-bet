from __future__ import annotations

from src.iching.core.tables import CAN_ORDER, CHI_ORDER, LUC_HOP, LUC_XUNG


def test_chi_order_length() -> None:
    assert len(CHI_ORDER) == 12
    assert CHI_ORDER[0] == "ty"
    assert CHI_ORDER[11] == "hoi"


def test_can_order_length() -> None:
    assert len(CAN_ORDER) == 10
    assert CAN_ORDER[0] == "giap"
    assert CAN_ORDER[9] == "quy"


def test_luc_xung_symmetric() -> None:
    for a, b in LUC_XUNG.items():
        assert LUC_XUNG[b] == a, f"LUC_XUNG not symmetric for {a}-{b}"


def test_luc_hop_symmetric() -> None:
    for a, b in LUC_HOP.items():
        assert LUC_HOP[b] == a, f"LUC_HOP not symmetric for {a}-{b}"


def test_luc_xung_ty_ngo() -> None:
    assert LUC_XUNG["ty"] == "ngo"
    assert LUC_XUNG["ngo"] == "ty"


def test_luc_hop_ty_suu() -> None:
    assert LUC_HOP["ty"] == "suu"
    assert LUC_HOP["suu"] == "ty"


def test_nap_chi_kien_yang_forward() -> None:
    from src.iching.core.tables import NAP_CHI

    assert NAP_CHI["kien"] == ["ty", "dan", "thin", "ngo", "than", "tuat"]


def test_nap_chi_khon_yin_reverse() -> None:
    from src.iching.core.tables import NAP_CHI

    assert NAP_CHI["khon"] == ["mui", "ti", "mao", "suu", "hoi", "dau"]


def test_thien_can_kien_noi_ngoai_differ() -> None:
    from src.iching.core.tables import THIEN_CAN

    noi, ngoai = THIEN_CAN["kien"]
    assert noi == "giap" and ngoai == "nham"


def test_the_ung_bat_thuan() -> None:
    from src.iching.core.tables import THE_UNG

    assert THE_UNG[0] == (6, 3)


def test_luc_than_offset_giap_at_same() -> None:
    from src.iching.core.tables import LUC_THAN_OFFSET

    assert LUC_THAN_OFFSET["giap"] == LUC_THAN_OFFSET["at"] == 0


def test_bits_to_trigram_roundtrip() -> None:
    from src.iching.core.tables import BITS_TO_TRIGRAM, TRIGRAM_BITS

    for name, bits in TRIGRAM_BITS.items():
        assert BITS_TO_TRIGRAM[bits] == name
