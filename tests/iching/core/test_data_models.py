from __future__ import annotations

from src.iching.core.data_models import HaoInfo, IChingResult

_HAOS = [HaoInfo(hao=i, luc_than="Huynh De", can_chi="Giap-Ty-Thuy") for i in range(1, 7)]


def test_ichingresult_new_fields_default_none() -> None:
    r = IChingResult(
        nhat_than="Ty-Thuy",
        nguyet_lenh="Dan-Moc",
        que_trai=_HAOS,
        que_phai=_HAOS,
        the_vi_tri=6,
        ung_vi_tri=3,
    )
    assert r.que_phai_cung_label is None
    assert r.que_trai_cung_label is None
    assert r.que_phai_xung_label is None
    assert r.que_trai_xung_label is None
    assert r.que_phai_hop_label is None
    assert r.que_trai_hop_label is None
    assert r.ngan_label is None
    assert r.structured_signals is None


def test_ichingresult_new_fields_set() -> None:
    r = IChingResult(
        nhat_than="Ty-Thuy",
        nguyet_lenh="Dan-Moc",
        que_trai=_HAOS,
        que_phai=_HAOS,
        the_vi_tri=6,
        ung_vi_tri=3,
        que_phai_cung_label="Du Hon",
        que_trai_cung_label="Quy Hon",
        que_phai_xung_label="Luc Xung",
        ngan_label="Phan Ngam",
        structured_signals={"schema_version": "1.0.0"},
    )
    assert r.que_phai_cung_label == "Du Hon"
    assert r.que_trai_cung_label == "Quy Hon"
    assert r.que_phai_xung_label == "Luc Xung"
    assert r.ngan_label == "Phan Ngam"
    assert r.structured_signals == {"schema_version": "1.0.0"}
