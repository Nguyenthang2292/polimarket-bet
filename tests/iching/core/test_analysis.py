from __future__ import annotations

from src.iching.core.analysis import calc_ngan_label, calc_tuan_khong, cung_label, is_luc_hop, is_luc_xung


def test_tuan_khong_giap_ty() -> None:
    assert calc_tuan_khong("giap", "ty") == frozenset({"tuat", "hoi"})


def test_tuan_khong_giap_tuat() -> None:
    assert calc_tuan_khong("giap", "tuat") == frozenset({"than", "dau"})


def test_tuan_khong_binh_ty() -> None:
    assert calc_tuan_khong("binh", "ty") == frozenset({"than", "dau"})


def test_is_luc_xung_true() -> None:
    assert is_luc_xung(["ty", "suu", "dan", "ngo", "mui", "than"]) is True


def test_is_luc_xung_false_partial() -> None:
    assert is_luc_xung(["ty", "suu", "dan", "ngo", "mui", "tuat"]) is False


def test_is_luc_xung_false_none() -> None:
    assert is_luc_xung(["ty", "suu", "dan", "ty", "suu", "dan"]) is False


def test_is_luc_hop_true() -> None:
    assert is_luc_hop(["ty", "dan", "mao", "suu", "hoi", "tuat"]) is True


def test_is_luc_hop_false() -> None:
    assert is_luc_hop(["ty", "dan", "mao", "suu", "hoi", "than"]) is False


def test_cung_label_du_hon() -> None:
    assert cung_label(6) == "Du Hồn"


def test_cung_label_quy_hon() -> None:
    assert cung_label(7) == "Quy Hồn"


def test_cung_label_none() -> None:
    for pos in range(6):
        assert cung_label(pos) is None


def test_ngan_label_no_moving() -> None:
    assert calc_ngan_label([False] * 6, ["ty"] * 6, ["ngo"] * 6) is None


def test_ngan_label_phan_ngam_all_moving() -> None:
    moving = [True] * 6
    di_chi = ["ty", "suu", "dan", "ngo", "mui", "than"]
    bien_di_chi = ["ngo", "mui", "than", "ty", "suu", "dan"]
    assert calc_ngan_label(moving, di_chi, bien_di_chi) == "Phản Ngâm"


def test_ngan_label_phuc_ngam_all_moving() -> None:
    moving = [True] * 6
    di_chi = ["ty", "suu", "dan", "ngo", "mui", "than"]
    assert calc_ngan_label(moving, di_chi, di_chi) == "Phục Ngâm"


def test_ngan_label_partial_moving_phan_ngam() -> None:
    moving = [True, False, False, False, False, False]
    di_chi = ["ty", "suu", "dan", "ngo", "mui", "than"]
    bien_di_chi = ["ngo", "suu", "dan", "ngo", "mui", "than"]
    assert calc_ngan_label(moving, di_chi, bien_di_chi) == "Phản Ngâm"


def test_ngan_label_mixed_not_uniform() -> None:
    moving = [True, True, False, False, False, False]
    di_chi = ["ty", "suu", "dan", "ngo", "mui", "than"]
    bien_di_chi = ["ngo", "than", "dan", "ngo", "mui", "than"]
    assert calc_ngan_label(moving, di_chi, bien_di_chi) is None
