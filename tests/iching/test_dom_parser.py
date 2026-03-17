"""Tests for IChingDomParser (static HTML fixtures only)."""

from __future__ import annotations

import pytest

from src.iching.core.data_models import IChingResult
from src.iching.core.dom_parser import IChingDomParser


SAMPLE_RESULT_HTML = """
<div class="container-cus ketqualapque">
  <div class="meta">Nhat than: Suu-Tho | Nguyet lenh: Ty-Thuy</div>

  <table class="tbl-lap-que">
    <tr>
      <th>Hao</th><th>T/U</th><th>Luc Than</th><th>Can Chi</th><th>P.Than</th><th>T.K</th>
    </tr>
    <tr><td>6</td><td></td><td>Huynh De</td><td>Tuat-Tho</td><td>-</td><td></td></tr>
    <tr><td>5</td><td></td><td>Tu Ton</td><td>Than-Kim</td><td>-</td><td></td></tr>
    <tr><td>4</td><td>The</td><td>Phụ Mẫu</td><td>Ngo-Hoa</td><td>Giap Ty</td><td>K</td></tr>
    <tr class="haodong"><td>3</td><td></td><td>The Tai</td><td>Thin-Tho</td><td>-</td><td></td></tr>
    <tr><td>2</td><td>Ung</td><td>Quan Quy</td><td>Dan-Moc</td><td>-</td><td></td></tr>
    <tr><td>1</td><td></td><td>The Tai</td><td>Ty-Thuy</td><td>-</td><td></td></tr>
  </table>

  <table class="tbl-lap-que">
    <tr>
      <th>Luc Than</th><th>Can Chi</th><th>Luc Thu</th><th>Hao</th>
    </tr>
    <tr><td>Huynh De</td><td>Tuat-Tho</td><td>Huyen Vu</td><td>6</td></tr>
    <tr><td>Tu Ton</td><td>Than-Kim</td><td>Bach Ho</td><td>5</td></tr>
    <tr><td>Phụ Mẫu</td><td>Ngo-Hoa</td><td>Dang Xa</td><td>4</td></tr>
    <tr><td>The Tai</td><td>Thin-Tho</td><td>Cau Tran</td><td>3</td></tr>
    <tr><td>Quan Quy</td><td>Dan-Moc</td><td>Chu Tuoc</td><td>2</td></tr>
    <tr><td>The Tai</td><td>Ty-Thuy</td><td>Thanh Long</td><td>1</td></tr>
  </table>
</div>
"""


IMAGE_ONLY_RESULT_HTML = """
<div class="container-cus ketqualapque">
  <p><img src="/quedich/example-id.png" /></p>
  <a class="btn-download" href="/quedich/example-id.png">Tai anh</a>
</div>
"""


def test_parse_returns_iching_result() -> None:
    parser = IChingDomParser()
    result = parser.parse(SAMPLE_RESULT_HTML)
    assert isinstance(result, IChingResult)


def test_parse_nhat_than_and_nguyet_lenh() -> None:
    result = IChingDomParser().parse(SAMPLE_RESULT_HTML)
    assert result.nhat_than == "Suu-Tho"
    assert result.nguyet_lenh == "Ty-Thuy"


def test_parse_que_trai_has_6_haos() -> None:
    result = IChingDomParser().parse(SAMPLE_RESULT_HTML)
    assert len(result.que_trai) == 6
    assert {h.hao for h in result.que_trai} == {1, 2, 3, 4, 5, 6}


def test_parse_que_phai_has_6_haos() -> None:
    result = IChingDomParser().parse(SAMPLE_RESULT_HTML)
    assert len(result.que_phai) == 6
    assert {h.hao for h in result.que_phai} == {1, 2, 3, 4, 5, 6}


def test_parse_the_vi_tri_is_valid() -> None:
    result = IChingDomParser().parse(SAMPLE_RESULT_HTML)
    assert result.the_vi_tri == 4


def test_parse_ung_vi_tri_is_valid() -> None:
    result = IChingDomParser().parse(SAMPLE_RESULT_HTML)
    assert result.ung_vi_tri == 2


def test_parse_hao3_is_dong() -> None:
    result = IChingDomParser().parse(SAMPLE_RESULT_HTML)
    hao3_trai = next((h for h in result.que_trai if h.hao == 3), None)
    assert hao3_trai is not None
    assert hao3_trai.is_dong is True


def test_parse_non_dong_hao_is_false() -> None:
    result = IChingDomParser().parse(SAMPLE_RESULT_HTML)
    non_dong = [h for h in result.que_trai if h.hao != 3]
    assert all(not h.is_dong for h in non_dong)


def test_parse_que_phai_has_luc_thu() -> None:
    result = IChingDomParser().parse(SAMPLE_RESULT_HTML)
    assert all(h.luc_thu for h in result.que_phai)


def test_parse_tk_positions() -> None:
    result = IChingDomParser().parse(SAMPLE_RESULT_HTML)
    assert result.tk_vi_tri == [4]


def test_parse_raises_on_empty_html() -> None:
    with pytest.raises(ValueError, match="ketqualapque"):
        IChingDomParser().parse("<html><body></body></html>")


def test_parse_raises_on_image_only_result() -> None:
    with pytest.raises(ValueError, match="image-only"):
        IChingDomParser().parse(IMAGE_ONLY_RESULT_HTML)
