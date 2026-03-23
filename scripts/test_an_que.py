"""
Tool test thủ công cho An Quẻ (Lục Hào Nạp Giáp).

Nhập 6 Hào (Âm/Dương + Động/Tĩnh) → gọi an_que() → hiển thị IChingResult.
Lỗi (kể cả NotImplementedError) được hiển thị đầy đủ trong GUI.

Chạy:
    python scripts/test_an_que.py
"""
from __future__ import annotations

# mypy: disable-error-code=attr-defined

import sys
import traceback as tb
from pathlib import Path
from typing import TYPE_CHECKING, Any, Protocol, cast

import dearpygui.dearpygui as _dpg  # type: ignore[import-untyped]

dpg: Any = cast(Any, _dpg)

if TYPE_CHECKING:
    from src.iching.core.data_models import IChingResult

# ── stdout UTF-8 (Windows cmd/PowerShell) ───────────────────────
class _Reconfigure(Protocol):
    def reconfigure(self, *, encoding: str) -> None: ...

if hasattr(sys.stdout, "reconfigure"):
    cast(_Reconfigure, sys.stdout).reconfigure(encoding="utf-8")

# ── Project root trên sys.path ───────────────────────────────────
_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

# ── Kích thước cửa sổ & ảnh ─────────────────────────────────────
WIN_W  = 1100
WIN_H  = 960
_IMG_W = 200
_IMG_H = 200
_ICON_W = 18
_ICON_H = 18

# ── Bảng màu ────────────────────────────────────────────────────
_C_DONG  = (255, 220,  50)
_C_THE   = (100, 200, 255)
_C_ERR   = (255,  80,  80)
_C_TRACE = (220, 120, 120)
_C_HDR   = (200, 200, 255)
_C_SUB   = (170, 170, 170)
_C_HAO   = (220, 220, 100)
_C_NHAT  = (150, 220, 150)
_C_NGUY  = (130, 200, 220)
_C_WHITE = (255, 255, 255)
_C_LABEL = (100, 180, 255)
_C_NGAN = (255, 160, 50)
_C_TK_RED = (255, 80, 80)

_ICON_SPECS: dict[str, tuple[str, str]] = {
    "ico_title": ("sparkles", "#c8c8ff"),
    "ico_submit": ("rocket", "#64c8ff"),
    "ico_phai": ("file_text", "#8cc8ff"),
    "ico_trai": ("repeat", "#8cc8ff"),
}

# ── Mapping hào → grouped_string ────────────────────────────────
# N = Sấp (2), S = Ngửa (3); xem image_generator.py
_HAO_TO_GROUP: dict[tuple[int, bool], str] = {
    (1, False): "NNS",   # Dương tĩnh (young yang, 7)
    (0, False): "NSS",   # Âm tĩnh    (young yin,  8)
    (1, True):  "SSS",   # Dương động  (old yang,   9)
    (0, True):  "NNN",   # Âm động    (old yin,    6)
}


def _lines_to_grouped(lines: list[int], moving: list[bool]) -> list[str]:
    return [_HAO_TO_GROUP[(line_value, is_moving)] for line_value, is_moving in zip(lines, moving)]


def _lines_to_grouped_trai(lines: list[int], moving: list[bool]) -> list[str]:
    """Quẻ trái: hào động bị đảo âm↔dương, hào tĩnh giữ nguyên."""
    result: list[str] = []
    for line_value, is_moving in zip(lines, moving):
        if is_moving:
            result.append("NSS" if line_value == 1 else "NNS")   # flip
        else:
            result.append(_HAO_TO_GROUP[(line_value, False)])
    return result


# ── Font (hỗ trợ tiếng Việt) ─────────────────────────────────────
def _load_font() -> None:
    candidates = [
        "C:/Windows/Fonts/arial.ttf",
        "C:/Windows/Fonts/segoeui.ttf",
        "C:/Windows/Fonts/tahoma.ttf",
    ]
    with dpg.font_registry():
        for path in candidates:
            if Path(path).exists():
                try:
                    with dpg.font(path, 16) as loaded_font:
                        dpg.add_font_range_hint(dpg.mvFontRangeHint_Default)
                        dpg.add_font_range_hint(dpg.mvFontRangeHint_Vietnamese)
                    dpg.bind_font(loaded_font)
                    return
                except Exception:
                    continue


# ── Texture registry ─────────────────────────────────────────────
def _init_textures() -> None:
    blank = [0.0] * (_IMG_W * _IMG_H * 4)
    with getattr(dpg, "texture_registry")():
        getattr(dpg, "add_dynamic_texture")(_IMG_W, _IMG_H, blank, tag="tex_phai")
        getattr(dpg, "add_dynamic_texture")(_IMG_W, _IMG_H, blank, tag="tex_trai")
        _register_icon_textures()


def _register_icon_textures() -> None:
    """Load static icon textures from src.utils.svg_icons (cairosvg-backed)."""
    try:
        from src.utils.svg_icons import get_dpg_texture_data
    except Exception:
        return

    for tex_tag, (icon_key, color) in _ICON_SPECS.items():
        try:
            texture = get_dpg_texture_data(
                key=icon_key,
                size=(_ICON_W, _ICON_H),
                color=color,
            )
        except Exception:
            texture = None

        if texture is None:
            continue

        width, height, rgba = texture
        try:
            dpg.add_static_texture(width, height, rgba, tag=tex_tag)
        except Exception:
            continue


def _add_icon_if_exists(tag: str) -> None:
    if dpg.does_item_exist(tag):
        dpg.add_image(tag)


def _update_texture(path: str, tex_tag: str, img_tag: str) -> None:
    _w, _h, _channels, data = cast(
        tuple[int, int, int, list[float]],
        getattr(dpg, "load_image")(path),
    )
    dpg.set_value(tex_tag, data)
    dpg.show_item(img_tag)


# ── Helpers ──────────────────────────────────────────────────────
def _read_input() -> tuple[list[int], list[bool]]:
    lines:  list[int]  = []
    moving: list[bool] = []
    for i in range(6):
        lines.append(0 if dpg.get_value(f"line_{i}") == "Âm" else 1)
        moving.append(bool(dpg.get_value(f"moving_{i}")))
    return lines, moving


_PHAI_COLS = ("hao", "the_ung", "luc_than", "can_chi", "phuc_than", "tk")
_TRAI_COLS = ("luc_than", "can_chi", "luc_thu", "tk", "hao")

# ── Label mapping cho V-S và 12 Trạng Thái ──────────────────────────────────
_VS_LABEL: dict[str, str] = {
    "vuong": "Vượng",
    "tuong": "Tướng",
    "huu":   "Hưu",
    "tu":    "Tù",
    "tu_":   "Tử",
}

_TS_LABEL: dict[str, str] = {
    "truong_sinh": "T.Sinh",
    "moc_duc":     "M.Đức",
    "quan_dai":    "Q.Đới",
    "lam_quan":    "L.Quan",
    "de_vuong":    "Đ.Vượng",
    "suy":         "Suy",
    "benh":        "Bệnh",
    "tu_dia":      "Tử",
    "mo":          "Mộ",
    "tuyet":       "Tuyệt",
    "thai":        "Thai",
    "duong":       "Dưỡng",
}

_VS_COLS = ("hao", "vs", "ts_ngay", "ts_thang")


def _clear_output() -> None:
    dpg.set_value("lbl_nhat_than",      "Nhật thần:   —")
    dpg.set_value("lbl_nguyet_lenh",    "Nguyệt lệnh: —")
    dpg.hide_item("error_group")
    dpg.hide_item("img_phai")
    dpg.hide_item("img_trai")
    dpg.set_value("lbl_que_phai_name",  "Quẻ Phải")
    dpg.set_value("lbl_que_trai_name",  "Quẻ Trái")
    dpg.set_value("lbl_phai_cung",    "")
    dpg.set_value("lbl_phai_xunghop", "")
    dpg.set_value("lbl_trai_cung",    "")
    dpg.set_value("lbl_trai_xunghop", "")
    dpg.set_value("lbl_ngan",         "")

    for i in range(6):
        for col in _PHAI_COLS:
            tag = f"p_{i}_{col}"
            try:
                dpg.set_value(tag, "")
                dpg.configure_item(tag, color=_C_WHITE)
            except SystemError:
                pass
        for col in _TRAI_COLS:
            tag = f"t_{i}_{col}"
            try:
                dpg.set_value(tag, "")
                dpg.configure_item(tag, color=_C_WHITE)
            except SystemError:
                pass
        for col in _VS_COLS:
            for prefix in ("vsp", "vst"):
                tag = f"{prefix}_{i}_{col}"
                try:
                    dpg.set_value(tag, "")
                    dpg.configure_item(tag, color=_C_WHITE)
                except SystemError:
                    pass


def _render_result(result: IChingResult) -> None:
    dpg.set_value("lbl_nhat_than",   f"Nhật thần:   {result.nhat_than}")
    dpg.set_value("lbl_nguyet_lenh", f"Nguyệt lệnh: {result.nguyet_lenh}")

    dpg.set_value("lbl_phai_cung", result.que_phai_cung_label or "")
    dpg.set_value("lbl_trai_cung", result.que_trai_cung_label or "")
    dpg.set_value("lbl_phai_xunghop", result.que_phai_xung_label or result.que_phai_hop_label or "")
    dpg.set_value("lbl_trai_xunghop", result.que_trai_xung_label or result.que_trai_hop_label or "")
    dpg.set_value("lbl_ngan", (result.ngan_label or "").upper())

    tk_set = set(result.tk_vi_tri or [])
    tk_set_trai = set(result.tk_vi_tri_trai or [])

    # ── Quẻ phải ────────────────────────────────────────────────
    for hao in result.que_phai:
        i = hao.hao - 1
        color = _C_DONG if hao.is_dong else _C_WHITE

        the_ung = ""
        if result.the_vi_tri is not None and hao.hao == result.the_vi_tri:
            the_ung = "★ Thế"
        elif result.ung_vi_tri is not None and hao.hao == result.ung_vi_tri:
            the_ung = "★ Ứng"

        cells = {
            "hao": str(hao.hao),
            "the_ung": the_ung,
            "luc_than": hao.luc_than,
            "can_chi": hao.can_chi,
            "phuc_than": hao.phuc_than or "",
            "tk": "",
        }
        for col, val in cells.items():
            dpg.set_value(f"p_{i}_{col}", val)
            dpg.configure_item(f"p_{i}_{col}", color=color)
        if the_ung:
            dpg.configure_item(f"p_{i}_the_ung", color=_C_THE)

        if hao.hao in tk_set:
            dpg.set_value(f"p_{i}_tk", "K")
            dpg.configure_item(f"p_{i}_tk", color=_C_TK_RED)
        else:
            dpg.set_value(f"p_{i}_tk", "")
            dpg.configure_item(f"p_{i}_tk", color=_C_WHITE)

    # ── Quẻ trái ────────────────────────────────────────────────
    for hao in result.que_trai:
        i = hao.hao - 1
        color = _C_DONG if hao.is_dong else _C_WHITE
        cells = {
            "luc_than": hao.luc_than,
            "can_chi": hao.can_chi,
            "luc_thu": hao.luc_thu or "—",
            "tk": "",
            "hao": str(hao.hao),
        }
        for col, val in cells.items():
            dpg.set_value(f"t_{i}_{col}", val)
            dpg.configure_item(f"t_{i}_{col}", color=color)

        if hao.hao in tk_set_trai:
            dpg.set_value(f"t_{i}_tk", "K")
            dpg.configure_item(f"t_{i}_tk", color=_C_TK_RED)
        else:
            dpg.set_value(f"t_{i}_tk", "")
            dpg.configure_item(f"t_{i}_tk", color=_C_WHITE)

    # ── Bảng V-S — Quẻ Phải ─────────────────────────────────────
    for hao in result.que_phai:
        i = hao.hao - 1
        color = _C_DONG if hao.is_dong else _C_WHITE
        dpg.set_value(f"vsp_{i}_hao",      hao.can_chi)
        dpg.set_value(f"vsp_{i}_vs",       _VS_LABEL.get(hao.vuong_suy or "", "—"))
        dpg.set_value(f"vsp_{i}_ts_ngay",  _TS_LABEL.get(hao.ts_ngay or "", "—"))
        dpg.set_value(f"vsp_{i}_ts_thang", _TS_LABEL.get(hao.ts_thang or "", "—"))
        for col in _VS_COLS:
            dpg.configure_item(f"vsp_{i}_{col}", color=color)

    # ── Bảng V-S — Quẻ Trái ─────────────────────────────────────
    for hao in result.que_trai:
        i = hao.hao - 1
        color = _C_DONG if hao.is_dong else _C_WHITE
        dpg.set_value(f"vst_{i}_hao",      hao.can_chi)
        dpg.set_value(f"vst_{i}_vs",       _VS_LABEL.get(hao.vuong_suy or "", "—"))
        dpg.set_value(f"vst_{i}_ts_ngay",  _TS_LABEL.get(hao.ts_ngay or "", "—"))
        dpg.set_value(f"vst_{i}_ts_thang", _TS_LABEL.get(hao.ts_thang or "", "—"))
        for col in _VS_COLS:
            dpg.configure_item(f"vst_{i}_{col}", color=color)


def _render_error(exc: Exception) -> None:
    dpg.set_value("err_short",     f"⚠  {type(exc).__name__}: {exc}")
    dpg.set_value("err_traceback", tb.format_exc())
    dpg.show_item("error_group")


# ── Callback ─────────────────────────────────────────────────────
def _on_submit() -> None:
    from src.iching.core.image_generator import create_hexagram_image
    from src.iching.core.local_builder import an_que

    lines, moving = _read_input()
    _clear_output()

    # Sinh ảnh từ input (độc lập với an_que — luôn chạy dù an_que lỗi)
    try:
        path = create_hexagram_image(_lines_to_grouped(lines, moving), "que_phai.png")
        _update_texture(path, "tex_phai", "img_phai")
    except Exception:
        pass

    try:
        path = create_hexagram_image(_lines_to_grouped_trai(lines, moving), "que_trai.png")
        _update_texture(path, "tex_trai", "img_trai")
    except Exception:
        pass

    try:
        result = an_que(lines, moving)
        _render_result(result)
    except Exception as exc:
        _render_error(exc)


# ── UI builders ──────────────────────────────────────────────────
_TBL_FLAGS: dict[str, bool] = dict(
    header_row=True,
    borders_innerH=True,
    borders_outerH=True,
    borders_innerV=True,
    borders_outerV=True,
    row_background=True,
    resizable=True,
)


def _build_input_panel() -> None:
    dpg.add_text(
        "INPUT   (Hào 6 = trên cùng  /  Hào 1 = dưới cùng)",
        color=_C_SUB, indent=4,
    )
    dpg.add_spacer(height=6)
    for display_hao in range(6, 0, -1):
        i = display_hao - 1
        with dpg.group(horizontal=True):
            dpg.add_text(f"  Hào {display_hao}", color=_C_HAO)
            dpg.add_spacer(width=10)
            dpg.add_radio_button(
                items=["Âm", "Dương"],
                tag=f"line_{i}",
                horizontal=True,
                default_value="Dương",
            )
            dpg.add_spacer(width=20)
            dpg.add_checkbox(label="Động", tag=f"moving_{i}", default_value=False)
    dpg.add_spacer(height=10)
    with dpg.group(horizontal=True):
        dpg.add_spacer(width=6)
        _add_icon_if_exists("ico_submit")
        dpg.add_button(
            label="An Quẻ",
            callback=_on_submit,
            width=140,
            height=34,
        )


def _build_image_panel() -> None:
    with dpg.group(horizontal=True):
        # ── Quẻ Phải ──────────────────────────────────────────────
        with getattr(dpg, "child_window")(width=310, height=240, border=False, no_scrollbar=True, no_scroll_with_mouse=True):
            with dpg.group(horizontal=True):
                dpg.add_spacer(width=52)
                _add_icon_if_exists("ico_phai")
                dpg.add_text("Quẻ Phải", tag="lbl_que_phai_name", color=_C_HDR)
                dpg.add_spacer(width=6)
                dpg.add_text("", tag="lbl_phai_cung", color=_C_LABEL)
            dpg.add_spacer(height=4)
            getattr(dpg, "add_image")("tex_phai", tag="img_phai", show=False, indent=52)
            dpg.add_spacer(height=4)
            dpg.add_text("", tag="lbl_phai_xunghop", color=_C_LABEL, indent=52)
        # ── Quẻ Trái ──────────────────────────────────────────────
        with getattr(dpg, "child_window")(width=-1, height=240, border=False, no_scrollbar=True, no_scroll_with_mouse=True):
            with dpg.group(horizontal=True):
                dpg.add_spacer(width=52)
                _add_icon_if_exists("ico_trai")
                dpg.add_text("Quẻ Trái", tag="lbl_que_trai_name", color=_C_HDR)
                dpg.add_spacer(width=6)
                dpg.add_text("", tag="lbl_trai_cung", color=_C_LABEL)
            dpg.add_spacer(height=4)
            getattr(dpg, "add_image")("tex_trai", tag="img_trai", show=False, indent=52)
            dpg.add_spacer(height=4)
            dpg.add_text("", tag="lbl_trai_xunghop", color=_C_LABEL, indent=52)


def _build_table_phai() -> None:
    with dpg.table(tag="tbl_phai", width=-1, **_TBL_FLAGS):
        dpg.add_table_column(label="Hào",       width_fixed=True, init_width_or_weight=42)
        dpg.add_table_column(label="T/Ứ",       width_fixed=True, init_width_or_weight=68)
        dpg.add_table_column(label="Lục Thân",  width_fixed=True, init_width_or_weight=95)
        dpg.add_table_column(label="Can Chi",   width_fixed=True, init_width_or_weight=145)
        dpg.add_table_column(label="P.Thần",    width_fixed=True, init_width_or_weight=80)
        dpg.add_table_column(label="T.K",       width_fixed=True, init_width_or_weight=38)
        for display_hao in range(6, 0, -1):
            i = display_hao - 1
            with dpg.table_row():
                dpg.add_text("", tag=f"p_{i}_hao")
                dpg.add_text("", tag=f"p_{i}_the_ung",   color=_C_THE)
                dpg.add_text("", tag=f"p_{i}_luc_than")
                dpg.add_text("", tag=f"p_{i}_can_chi")
                dpg.add_text("", tag=f"p_{i}_phuc_than", color=_C_SUB)
                dpg.add_text("", tag=f"p_{i}_tk")


def _build_table_trai() -> None:
    with dpg.table(tag="tbl_trai", width=-1, **_TBL_FLAGS):
        dpg.add_table_column(label="Lục Thân",  width_fixed=True, init_width_or_weight=95)
        dpg.add_table_column(label="Can Chi",   width_fixed=True, init_width_or_weight=145)
        dpg.add_table_column(label="Lục Thú",   width_fixed=True, init_width_or_weight=95)
        dpg.add_table_column(label="T.K",       width_fixed=True, init_width_or_weight=38)
        dpg.add_table_column(label="Hào",       width_fixed=True, init_width_or_weight=42)
        for display_hao in range(6, 0, -1):
            i = display_hao - 1
            with dpg.table_row():
                dpg.add_text("", tag=f"t_{i}_luc_than")
                dpg.add_text("", tag=f"t_{i}_can_chi")
                dpg.add_text("", tag=f"t_{i}_luc_thu",  color=_C_SUB)
                dpg.add_text("", tag=f"t_{i}_tk")
                dpg.add_text("", tag=f"t_{i}_hao")


def _build_table_vs_phai() -> None:
    with dpg.table(tag="tbl_vs_phai", width=-1, **_TBL_FLAGS):
        dpg.add_table_column(label="Hào",      width_fixed=True, init_width_or_weight=145)
        dpg.add_table_column(label="V-S",      width_fixed=True, init_width_or_weight=68)
        dpg.add_table_column(label="T.S-Ngày", width_fixed=True, init_width_or_weight=80)
        dpg.add_table_column(label="T.S-Tháng",width_fixed=True, init_width_or_weight=80)
        for display_hao in range(6, 0, -1):
            i = display_hao - 1
            with dpg.table_row():
                dpg.add_text("", tag=f"vsp_{i}_hao")
                dpg.add_text("", tag=f"vsp_{i}_vs")
                dpg.add_text("", tag=f"vsp_{i}_ts_ngay")
                dpg.add_text("", tag=f"vsp_{i}_ts_thang")


def _build_table_vs_trai() -> None:
    with dpg.table(tag="tbl_vs_trai", width=-1, **_TBL_FLAGS):
        dpg.add_table_column(label="Hào",      width_fixed=True, init_width_or_weight=145)
        dpg.add_table_column(label="V-S",      width_fixed=True, init_width_or_weight=68)
        dpg.add_table_column(label="T.S-Ngày", width_fixed=True, init_width_or_weight=80)
        dpg.add_table_column(label="T.S-Tháng",width_fixed=True, init_width_or_weight=80)
        for display_hao in range(6, 0, -1):
            i = display_hao - 1
            with dpg.table_row():
                dpg.add_text("", tag=f"vst_{i}_hao")
                dpg.add_text("", tag=f"vst_{i}_vs")
                dpg.add_text("", tag=f"vst_{i}_ts_ngay")
                dpg.add_text("", tag=f"vst_{i}_ts_thang")


def _build_ui() -> None:
    with dpg.window(
        label="Test An Quẻ",
        tag="main_window",
        width=WIN_W,
        height=WIN_H,
        no_close=True,
    ):
        with dpg.group(horizontal=True):
            _add_icon_if_exists("ico_title")
            dpg.add_text("Test An Quẻ — Lục Hào Nạp Giáp", color=_C_HDR)
        dpg.add_separator()
        dpg.add_spacer(height=6)

        # ── TOP: Input (trái) | Ảnh quẻ (phải) ─────────────────
        with dpg.group(horizontal=True):
            with getattr(dpg, "child_window")(width=400, height=250, border=False, no_scrollbar=True, no_scroll_with_mouse=True):
                _build_input_panel()
            with getattr(dpg, "child_window")(width=-1, height=250, border=False, no_scrollbar=True, no_scroll_with_mouse=True):
                _build_image_panel()

        dpg.add_separator()
        dpg.add_spacer(height=4)

        # ── Nhật thần | Nguyệt lệnh | Phản/Phục Ngâm ───────────
        with dpg.group(horizontal=True):
            dpg.add_spacer(width=6)
            dpg.add_text("Nhật thần:   —", tag="lbl_nhat_than",   color=_C_NHAT)
            dpg.add_spacer(width=30)
            dpg.add_text("Nguyệt lệnh: —", tag="lbl_nguyet_lenh", color=_C_NGUY)
            dpg.add_spacer(width=30)
            dpg.add_text("", tag="lbl_ngan", color=_C_NGAN)
        dpg.add_spacer(height=4)

        # ── BOTTOM: Quẻ Phải (trái) | Quẻ Trái (phải) ──────────
        with dpg.group(horizontal=True):
            with getattr(dpg, "child_window")(width=534, height=225, border=True, no_scrollbar=True, no_scroll_with_mouse=True):
                _build_table_phai()
            dpg.add_spacer(width=4)
            with getattr(dpg, "child_window")(width=-1, height=225, border=True, no_scrollbar=True, no_scroll_with_mouse=True):
                _build_table_trai()

        dpg.add_spacer(height=4)

        # ── V-S: Vượng Suy + 12 Trạng Thái ──────────────────────
        with dpg.group(horizontal=True):
            with getattr(dpg, "child_window")(width=534, height=175, border=True, no_scrollbar=True, no_scroll_with_mouse=True):
                _build_table_vs_phai()
            dpg.add_spacer(width=4)
            with getattr(dpg, "child_window")(width=-1, height=175, border=True, no_scrollbar=True, no_scroll_with_mouse=True):
                _build_table_vs_trai()

        dpg.add_spacer(height=6)
        dpg.add_separator()

        # ── Error box (ẩn mặc định) ──────────────────────────────
        with dpg.group(tag="error_group", show=False):
            dpg.add_spacer(height=4)
            dpg.add_text("", tag="err_short",     color=_C_ERR,   wrap=WIN_W - 30, indent=8)
            dpg.add_spacer(height=4)
            dpg.add_text("", tag="err_traceback", color=_C_TRACE, wrap=WIN_W - 30, indent=8)


# ── Entry point ──────────────────────────────────────────────────
def main() -> None:
    dpg.create_context()
    _init_textures()
    _load_font()

    dpg.create_viewport(
        title="Test An Quẻ — Lục Hào Nạp Giáp",
        width=WIN_W + 20,
        height=WIN_H + 40,
        resizable=True,
    )
    dpg.setup_dearpygui()
    _build_ui()

    dpg.set_primary_window("main_window", True)
    dpg.show_viewport()
    dpg.start_dearpygui()
    dpg.destroy_context()


if __name__ == "__main__":
    main()



