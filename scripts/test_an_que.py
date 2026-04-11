
"""
Unified I Ching app:
- Tab 1: An Que (manual line input)
- Tab 2: Du Doan (RAG prediction from shared result or uploaded image)
"""
from __future__ import annotations

# mypy: disable-error-code=attr-defined

import asyncio
import os
import sys
import threading
import traceback as tb
from datetime import datetime
from pathlib import Path
from typing import Any, Protocol, cast

import dearpygui.dearpygui as _dpg  # type: ignore[import-untyped]
from dotenv import find_dotenv, load_dotenv


dpg: Any = cast(Any, _dpg)


# -- stdout UTF-8 (Windows cmd/PowerShell) ------------------------------------
class _Reconfigure(Protocol):
    def reconfigure(self, *, encoding: str) -> None: ...


if hasattr(sys.stdout, "reconfigure"):
    cast(_Reconfigure, sys.stdout).reconfigure(encoding="utf-8")


# -- Project root on sys.path --------------------------------------------------
_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))


from src.iching._config import KNOWLEDGE_DIR
from src.iching.core.data_models import IChingResult
from src.iching.core.result_extractor import IChingResultExtractor
from src.iching.rag.chain import ChainResult, RAGChain, StepResult
from src.iching.rag.knowledge_loader import KnowledgeLoader, ReasoningStep


BETTING_KNOWLEDGE_DIR = KNOWLEDGE_DIR / "predict" / "betting"
load_dotenv(find_dotenv(usecwd=True))


# -- Window --------------------------------------------------------------------
WIN_W = 1200
WIN_H = 1060
_IMG_W = 200
_IMG_H = 200
_ICON_W = 18
_ICON_H = 18


# -- Theme colors --------------------------------------------------------------
_C_DONG = (255, 220, 50)
_C_THE = (100, 200, 255)
_C_ERR = (255, 80, 80)
_C_TRACE = (220, 120, 120)
_C_HDR = (200, 200, 255)
_C_SUB = (170, 170, 170)
_C_HAO = (220, 220, 100)
_C_NHAT = (150, 220, 150)
_C_NGUY = (130, 200, 220)
_C_WHITE = (255, 255, 255)
_C_LABEL = (100, 180, 255)
_C_NGAN = (255, 160, 50)
_C_TK_RED = (255, 80, 80)


_ICON_SPECS: dict[str, tuple[str, str]] = {
    "ico_title": ("sparkles", "#c8c8ff"),
    "ico_submit": ("rocket", "#64c8ff"),
    "ico_send": ("rocket", "#64c8ff"),
    "ico_predict": ("bar_chart_2", "#64c8ff"),
    "ico_phai": ("scroll_text", "#8cc8ff"),
    "ico_trai": ("scroll_text", "#8cc8ff"),
}


# -- Date input modes ----------------------------------------------------------
_DATE_MODE_NOW    = "Ngày hiện tại"
_DATE_MODE_DUONG  = "Dương lịch"
_DATE_MODE_CANCHI = "Can-Chi"

from src.iching.core.tables import CAN_ORDER, CHI_ORDER, CAN_DISPLAY, CHI_DISPLAY  # noqa: E402

_CAN_ITEMS = [CAN_DISPLAY[c] for c in CAN_ORDER]
_CHI_ITEMS = [CHI_DISPLAY[c] for c in CHI_ORDER]
_CAN_REV   = {v: k for k, v in CAN_DISPLAY.items()}
_CHI_REV   = {v: k for k, v in CHI_DISPLAY.items()}


# -- Betting modes -------------------------------------------------------------
_BETTING_MODES: dict[str, set[str] | None] = {
    "Tất cả": None,
    "Đánh bạc (Casino)": {
        "tong-quan",
        "tai-o-the-cung",
        "tai-o-ung-cung",
        "tai-dong-sinh-nguoi-khac",
        "quan-huynh-cung-dong",
    },
    "Đua ngựa": {
        "tong-quan",
        "tai-o-the-cung",
        "tai-o-ung-cung",
        "tai-dong-sinh-nguoi-khac",
        "quan-huynh-cung-dong",
        "dua-ngua-xep-hang",
    },
    "Xổ số / Vé số": {
        "tong-quan",
        "tai-o-the-cung",
        "tai-o-ung-cung",
        "tai-dong-sinh-nguoi-khac",
        "quan-huynh-cung-dong",
        "xo-so-ve-so",
        "tim-ma-so",
    },
}


class _StreamingRAGChain(RAGChain):
    """RAG chain with per-step callback and optional mode-based filtering."""

    def __init__(
        self,
        *,
        on_step_done: Any,
        on_chain_done: Any,
        allowed_step_ids: set[str] | None = None,
        **kwargs: object,
    ) -> None:
        super().__init__(**kwargs)  # type: ignore[arg-type]
        self._on_step_done = on_step_done
        self._on_chain_done = on_chain_done
        self._allowed_step_ids = allowed_step_ids

    async def run(self, iching_result: IChingResult) -> ChainResult:
        working_hexagram = self._ensure_structured_signals(iching_result)
        all_steps = self.loader.load_steps()
        steps_meta = (
            all_steps
            if self._allowed_step_ids is None
            else [s for s in all_steps if s.step_id in self._allowed_step_ids]
        )

        results: list[StepResult] = []
        accumulated_context = ""

        for idx, step in enumerate(steps_meta):
            docs = self.loader.load_topic(step.file)
            prompt = self._build_prompt(working_hexagram, docs, step, accumulated_context)
            response = await self.gemini.complete(prompt)
            step_result = StepResult(step.step_id, step.topic, response)
            results.append(step_result)
            accumulated_context += f"\n### {step.topic}\n{response}\n"
            self._on_step_done(idx, step_result)

        final = await self._synthesize(working_hexagram, accumulated_context)
        chain_result = ChainResult(
            steps=results,
            final_interpretation=final,
            hexagram_context=working_hexagram.to_dict(),
        )
        self._on_chain_done(chain_result)
        return chain_result


# -- Module state --------------------------------------------------------------
_large_font: int | None = None
_last_result: IChingResult | None = None
_shared_result: IChingResult | None = None
_predict_image_path: str = ""
_all_steps: list[ReasoningStep] = []


# -- Mapping hao -> grouped string ---------------------------------------------
_HAO_TO_GROUP: dict[tuple[int, bool], str] = {
    (1, False): "NNS",  # Duong tinh (young yang, 7)
    (0, False): "NSS",  # Am tinh    (young yin,  8)
    (1, True): "SSS",  # Duong dong  (old yang,   9)
    (0, True): "NNN",  # Am dong     (old yin,    6)
}


def _lines_to_grouped(lines: list[int], moving: list[bool]) -> list[str]:
    return [_HAO_TO_GROUP[(line_value, is_moving)] for line_value, is_moving in zip(lines, moving)]


def _lines_to_grouped_trai(lines: list[int], moving: list[bool]) -> list[str]:
    """Que trai: hao dong bi dao am<->duong, hao tinh giu nguyen."""
    result: list[str] = []
    for line_value, is_moving in zip(lines, moving):
        if is_moving:
            result.append("NSS" if line_value == 1 else "NNS")
        else:
            result.append(_HAO_TO_GROUP[(line_value, False)])
    return result


# -- Font ----------------------------------------------------------------------
def _load_font() -> None:
    global _large_font

    candidates = [
        "C:/Windows/Fonts/arial.ttf",     # Arial: clean Latin + Vietnamese
        "C:/Windows/Fonts/segoeui.ttf",   # Segoe UI fallback
        "C:/Windows/Fonts/tahoma.ttf",    # Tahoma fallback
    ]
    with dpg.font_registry():
        for path in candidates:
            if Path(path).exists():
                try:
                    with dpg.font(path, 16) as default_font:
                        dpg.add_font_range_hint(dpg.mvFontRangeHint_Default)
                        dpg.add_font_range_hint(dpg.mvFontRangeHint_Vietnamese)
                        dpg.add_font_range(0x2600, 0x26FF)
                        dpg.add_font_range(0x25A0, 0x25FF)
                    with dpg.font(path, 36) as large_font:
                        dpg.add_font_range_hint(dpg.mvFontRangeHint_Default)
                        dpg.add_font_range_hint(dpg.mvFontRangeHint_Vietnamese)
                    dpg.bind_font(default_font)
                    _large_font = large_font
                    return
                except Exception:
                    continue

# -- Texture registry ----------------------------------------------------------
def _init_textures() -> None:
    blank = [0.0] * (_IMG_W * _IMG_H * 4)
    with getattr(dpg, "texture_registry")():
        getattr(dpg, "add_dynamic_texture")(_IMG_W, _IMG_H, blank, tag="tex_phai")
        getattr(dpg, "add_dynamic_texture")(_IMG_W, _IMG_H, blank, tag="tex_trai")
        _register_icon_textures()


def _make_fallback_icon(color_hex: str, size: tuple[int, int]) -> tuple[int, int, list[float]] | None:
    """Colored circle fallback when cairosvg is unavailable."""
    try:
        from PIL import Image, ImageDraw  # type: ignore

        w, h = size
        img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        draw = ImageDraw.Draw(img)
        hex_str = color_hex.lstrip("#")
        r, g, b = int(hex_str[0:2], 16), int(hex_str[2:4], 16), int(hex_str[4:6], 16)
        draw.ellipse([2, 2, w - 3, h - 3], fill=(r, g, b, 255))
        raw = img.tobytes()
        return (w, h, [v / 255.0 for v in raw])
    except Exception:
        return None


def _register_icon_textures() -> None:
    try:
        from src.utils.svg_icons import get_dpg_texture_data
        _svg_ok = True
    except Exception:
        _svg_ok = False

    for tex_tag, (icon_key, color) in _ICON_SPECS.items():
        texture = None
        if _svg_ok:
            try:
                texture = get_dpg_texture_data(
                    key=icon_key,
                    size=(_ICON_W, _ICON_H),
                    color=color,
                )
            except Exception:
                pass

        if texture is None:
            texture = _make_fallback_icon(color, (_ICON_W, _ICON_H))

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


# -- Helpers -------------------------------------------------------------------
def _read_input() -> tuple[list[int], list[bool]]:
    lines: list[int] = []
    moving: list[bool] = []
    for i in range(6):
        lines.append(0 if dpg.get_value(f"line_{i}") == "Âm" else 1)
        moving.append(bool(dpg.get_value(f"moving_{i}")))
    return lines, moving


_PHAI_COLS = ("hao", "the_ung", "luc_than", "can_chi", "phuc_than", "tk")
_TRAI_COLS = ("luc_than", "can_chi", "luc_thu", "tk", "hao")

_VS_LABEL: dict[str, str] = {
    "vuong": "Vượng",
    "tuong": "Tướng",
    "huu": "Hưu",
    "tu": "Tù",
    "tu_": "Tử",
}

_TS_LABEL: dict[str, str] = {
    "truong_sinh": "T.Sinh",
    "moc_duc": "M.Dục",
    "quan_dai": "Q.Đới",
    "lam_quan": "L.Quan",
    "de_vuong": "Đ.Vượng",
    "suy": "Suy",
    "benh": "Bệnh",
    "tu_dia": "Tử",
    "mo": "Mộ",
    "tuyet": "Tuyệt",
    "thai": "Thai",
    "duong": "Dưỡng",
}

_VS_COLS = ("hao", "vs", "ts_ngay", "ts_thang")


def _clear_output() -> None:
    dpg.set_value("lbl_nhat_than", "Nhật thần:   —")
    dpg.set_value("lbl_nguyet_lenh", "Nguyệt lệnh: —")
    dpg.hide_item("error_group")
    dpg.hide_item("img_phai")
    dpg.hide_item("img_trai")
    dpg.set_value("lbl_que_phai_name", "Quẻ Phải")
    dpg.set_value("lbl_que_trai_name", "Quẻ Trái")
    dpg.set_value("lbl_phai_cung", "")
    dpg.set_value("lbl_phai_xunghop", "")
    dpg.set_value("lbl_trai_cung", "")
    dpg.set_value("lbl_trai_xunghop", "")
    dpg.set_value("lbl_ngan", "")

    if dpg.does_item_exist("grp_send_to_predict"):
        dpg.hide_item("grp_send_to_predict")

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
    dpg.set_value("lbl_nhat_than", f"Nhật thần:   {result.nhat_than}")
    dpg.set_value("lbl_nguyet_lenh", f"Nguyệt lệnh: {result.nguyet_lenh}")

    dpg.set_value("lbl_phai_cung", result.que_phai_cung_label or "")
    dpg.set_value("lbl_trai_cung", result.que_trai_cung_label or "")
    dpg.set_value("lbl_phai_xunghop", result.que_phai_xung_label or result.que_phai_hop_label or "")
    dpg.set_value("lbl_trai_xunghop", result.que_trai_xung_label or result.que_trai_hop_label or "")
    dpg.set_value("lbl_ngan", (result.ngan_label or "").upper())

    tk_set = set(result.tk_vi_tri or [])
    tk_set_trai = set(result.tk_vi_tri_trai or [])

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

    for hao in result.que_phai:
        i = hao.hao - 1
        color = _C_DONG if hao.is_dong else _C_WHITE
        dpg.set_value(f"vsp_{i}_hao", hao.can_chi)
        dpg.set_value(f"vsp_{i}_vs", _VS_LABEL.get(hao.vuong_suy or "", "—"))
        dpg.set_value(f"vsp_{i}_ts_ngay", _TS_LABEL.get(hao.ts_ngay or "", "—"))
        dpg.set_value(f"vsp_{i}_ts_thang", _TS_LABEL.get(hao.ts_thang or "", "—"))
        for col in _VS_COLS:
            dpg.configure_item(f"vsp_{i}_{col}", color=color)

    for hao in result.que_trai:
        i = hao.hao - 1
        color = _C_DONG if hao.is_dong else _C_WHITE
        dpg.set_value(f"vst_{i}_hao", hao.can_chi)
        dpg.set_value(f"vst_{i}_vs", _VS_LABEL.get(hao.vuong_suy or "", "—"))
        dpg.set_value(f"vst_{i}_ts_ngay", _TS_LABEL.get(hao.ts_ngay or "", "—"))
        dpg.set_value(f"vst_{i}_ts_thang", _TS_LABEL.get(hao.ts_thang or "", "—"))
        for col in _VS_COLS:
            dpg.configure_item(f"vst_{i}_{col}", color=color)


def _render_error(exc: Exception) -> None:
    dpg.set_value("err_short", f"⚠  {type(exc).__name__}: {exc}")
    dpg.set_value("err_traceback", tb.format_exc())
    dpg.show_item("error_group")

# -- Tab 1 callbacks -----------------------------------------------------------
def _on_submit() -> None:
    global _last_result

    from src.iching.core.image_generator import create_hexagram_image
    from src.iching.core.local_builder import an_que, an_que_from_canchi

    lines, moving = _read_input()
    _clear_output()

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
        mode = cast(str, dpg.get_value("date_mode_radio"))

        if mode == _DATE_MODE_DUONG:
            year  = int(dpg.get_value("inp_year"))
            month = int(dpg.get_value("inp_month"))
            day   = int(dpg.get_value("inp_day"))
            hour, minute = (23, 30) if dpg.get_value("chk_sang_ngay") else (12, 0)
            result = an_que(lines, moving, dt=datetime(year, month, day, hour, minute))

        elif mode == _DATE_MODE_CANCHI:
            result = an_que_from_canchi(
                lines, moving,
                nhat_can   = _CAN_REV[cast(str, dpg.get_value("cmb_nhat_can"))],
                nhat_chi   = _CHI_REV[cast(str, dpg.get_value("cmb_nhat_chi"))],
                nguyet_chi = _CHI_REV[cast(str, dpg.get_value("cmb_nguyet_chi"))],
            )

        else:  # _DATE_MODE_NOW
            result = an_que(lines, moving)

        _last_result = result
        _render_result(result)
        dpg.show_item("grp_send_to_predict")
    except Exception as exc:
        _render_error(exc)


def _on_send_to_predict() -> None:
    global _shared_result
    _shared_result = _last_result
    _refresh_predict_summary()
    dpg.set_value("predict_source_radio", "Từ An Quẻ")
    _apply_predict_source("Từ An Quẻ")
    dpg.set_value("main_tabs", "tab_du_doan")


# -- Tab 2 callbacks -----------------------------------------------------------
def _apply_predict_source(source: str) -> None:
    if source == "Từ An Quẻ":
        dpg.show_item("grp_predict_summary")
        dpg.hide_item("grp_predict_file")
        dpg.configure_item("predict_run_btn", enabled=_shared_result is not None)
    else:
        dpg.hide_item("grp_predict_summary")
        dpg.show_item("grp_predict_file")
        dpg.configure_item("predict_run_btn", enabled=bool(_predict_image_path))


def _refresh_predict_summary() -> None:
    r = _shared_result
    if r is None:
        dpg.set_value("lbl_predict_badge", "⚠ Chưa có quẻ — hãy chạy An Quẻ trước")
        dpg.configure_item("lbl_predict_badge", color=(255, 215, 0))
        dpg.set_value("lbl_predict_summary_nhat", "")
        dpg.set_value("lbl_predict_summary_the_ung", "")
        dpg.set_value("lbl_predict_summary_dong", "")
    else:
        dpg.set_value("lbl_predict_badge", "✓ Đã nhận quẻ từ An Quẻ")
        dpg.configure_item("lbl_predict_badge", color=(60, 220, 100))
        dpg.set_value(
            "lbl_predict_summary_nhat",
            f"Nhật Thần: {r.nhat_than}   Nguyệt Lệnh: {r.nguyet_lenh}",
        )
        dpg.set_value(
            "lbl_predict_summary_the_ung",
            f"Thế: Hào {r.the_vi_tri}   Ứng: Hào {r.ung_vi_tri}",
        )
        dong_nums = [str(h.hao) for h in r.que_phai if h.is_dong]
        dpg.set_value(
            "lbl_predict_summary_dong",
            f"Hào động: {', '.join(dong_nums) or 'không có'}",
        )


def _on_predict_file_selected(sender: Any, app_data: Any) -> None:
    global _predict_image_path
    path = ""
    if isinstance(app_data, dict):
        path = cast(str, app_data.get("file_path_name", ""))
    if path:
        _predict_image_path = path
        dpg.set_value("predict_file_label", Path(path).name)
        dpg.configure_item("predict_run_btn", enabled=True)


def _reset_predict_output() -> None:
    for step in _all_steps:
        dpg.configure_item(f"pd_step_group_{step.step_id}", show=False)
        dpg.set_value(f"pd_step_text_{step.step_id}", "")

    for tag in (
        "pd_synthesis_sep",
        "pd_synthesis_label",
        "pd_synthesis_text",
        "pd_verdict_sep",
        "pd_verdict_label",
        "pd_verdict_text",
        "pd_verdict_sub",
    ):
        dpg.configure_item(tag, show=False)

    dpg.set_value("pd_synthesis_text", "")
    dpg.set_value("pd_verdict_text", "")
    dpg.set_value("pd_verdict_sub", "")


def _show_predict_verdict(verdict: str) -> None:
    if verdict == "YES":
        color, label = (60, 220, 100), "NÊN ĐẶT CƯỢC"
    elif verdict == "NO":
        color, label = (255, 80, 80), "KHÔNG NÊN ĐẶT CƯỢC"
    else:
        color, label = (255, 215, 0), "KHÔNG XÁC ĐỊNH"

    dpg.configure_item("pd_verdict_sep", show=True)
    dpg.configure_item("pd_verdict_label", show=True)
    dpg.configure_item("pd_verdict_text", default_value=verdict, color=color, show=True)
    dpg.configure_item("pd_verdict_sub", default_value=label, color=color, show=True)


def _make_llm_client() -> object:
    """Tạo LLM client (Gemini hoặc OpenAI) dựa theo lựa chọn trong UI."""
    provider = cast(str, dpg.get_value("llm_provider_radio")) if dpg.does_item_exist("llm_provider_radio") else "Gemini"
    if provider == "OpenAI":
        from src.enrichment.openai_text_client import OpenAITextClient
        api_key = os.environ.get("OPENAI_API_KEY", "")
        model = os.environ.get("OPENAI_TEXT_MODEL", "auto")
        return OpenAITextClient(api_key=api_key, model=model)
    # Default: Gemini
    from src.enrichment.gemini_text_client import GeminiTextClient
    api_key = os.environ.get("GEMINI_TEXT_API_KEY", "")
    model = os.environ.get("GEMINI_TEXT_MODEL", "auto")
    return GeminiTextClient(api_key=api_key, model=model)


async def _run_pipeline_direct(iching_result: IChingResult, mode: str) -> None:
    allowed_ids = _BETTING_MODES.get(mode)
    active_steps = _all_steps if allowed_ids is None else [s for s in _all_steps if s.step_id in allowed_ids]
    total = len(active_steps)
    provider = cast(str, dpg.get_value("llm_provider_radio")) if dpg.does_item_exist("llm_provider_radio") else "Gemini"
    dpg.set_value("predict_status", f"Chạy RAG [{mode}] — {total} bước... ({provider})")

    def on_step_done(idx: int, step: StepResult) -> None:
        dpg.configure_item(f"pd_step_group_{step.step_id}", show=True)
        dpg.set_value(f"pd_step_text_{step.step_id}", step.reasoning)
        dpg.set_value(
            "predict_status",
            f"Trạng thái: [{mode}] Bước {idx + 1}/{total} — {step.topic}",
        )

    def on_chain_done(chain_result: ChainResult) -> None:
        dpg.configure_item("pd_synthesis_sep", show=True)
        dpg.configure_item("pd_synthesis_label", show=True)
        dpg.configure_item(
            "pd_synthesis_text",
            default_value=chain_result.final_interpretation,
            show=True,
        )
        dpg.set_value("predict_status", "Trạng thái: Đang rút ra kết luận YES/NO...")

    try:
        llm_client = _make_llm_client()
        chain = _StreamingRAGChain(
            knowledge_dir=BETTING_KNOWLEDGE_DIR,
            llm_client=llm_client,  # type: ignore[arg-type]
            base_knowledge_dir=KNOWLEDGE_DIR,
            allowed_step_ids=allowed_ids,
            on_step_done=on_step_done,
            on_chain_done=on_chain_done,
        )
        chain_result = await chain.run(iching_result)
    except Exception as exc:
        err_str = str(exc)
        msg = (
            "Lỗi mạng: Không kết nối được API."
            if ("10060" in err_str or "timed out" in err_str.lower() or "WinError" in err_str)
            else f"Lỗi RAG: {exc}"
        )
        dpg.set_value("predict_status", msg)
        dpg.configure_item("predict_run_btn", enabled=True)
        return

    try:
        verdict_prompt = (
            f"Dựa trên phân tích quẻ I Ching (loại cược: {mode}) dưới đây, "
            "hãy đưa ra kết luận CUỐI CÙNG cho quyết định đặt cược:\n\n"
            f"{chain_result.final_interpretation}\n\n"
            "Chỉ trả lời đúng 1 từ: YES hoặc NO."
        )
        raw = await chain.gemini.complete(verdict_prompt)
        verdict = "YES" if "YES" in raw.upper() else "NO"
    except Exception:
        verdict = "?"

    _show_predict_verdict(verdict)
    dpg.set_value("predict_status", f"Trạng thái: Hoàn thành! [{mode}]")
    dpg.configure_item("predict_run_btn", enabled=True)


async def _run_pipeline_from_image(image_path: str, mode: str) -> None:
    api_key = os.environ.get("GEMINI_TEXT_API_KEY", "")
    dpg.set_value("predict_status", "Trạng thái: Đang OCR ảnh bằng Gemini...")

    try:
        extractor = IChingResultExtractor(api_key=api_key)
        iching_result = extractor.extract_from_image(image_path)
    except Exception as exc:
        dpg.set_value("predict_status", f"Lỗi OCR: {exc}")
        dpg.configure_item("predict_run_btn", enabled=True)
        return

    if iching_result is None:
        dpg.set_value("predict_status", "Lỗi: Không đọc được quẻ từ ảnh.")
        dpg.configure_item("predict_run_btn", enabled=True)
        return

    await _run_pipeline_direct(iching_result, mode)


def _on_predict_run_clicked() -> None:
    source = cast(str, dpg.get_value("predict_source_radio"))
    mode = cast(str, dpg.get_value("predict_mode_combo"))

    _reset_predict_output()
    dpg.configure_item("predict_run_btn", enabled=False)
    dpg.set_value("predict_status", "Trạng thái: Đang khởi động...")

    if source == "Từ An Quẻ":
        if _shared_result is None:
            dpg.set_value("predict_status", "Lỗi: Chưa có quẻ từ An Quẻ.")
            dpg.configure_item("predict_run_btn", enabled=True)
            return
        threading.Thread(
            target=lambda: asyncio.run(_run_pipeline_direct(_shared_result, mode)),
            daemon=True,
        ).start()
        return

    if not _predict_image_path or not Path(_predict_image_path).exists():
        dpg.set_value("predict_status", "Lỗi: Chưa chọn file hoặc file không tồn tại.")
        dpg.configure_item("predict_run_btn", enabled=True)
        return

    threading.Thread(
        target=lambda: asyncio.run(_run_pipeline_from_image(_predict_image_path, mode)),
        daemon=True,
    ).start()


# -- UI builders ----------------------------------------------------------------
_TBL_FLAGS: dict[str, bool] = dict(
    header_row=True,
    borders_innerH=True,
    borders_outerH=True,
    borders_innerV=True,
    borders_outerV=True,
    row_background=True,
    resizable=True,
)


def _on_date_mode_changed(mode: str) -> None:
    dpg.configure_item("grp_date_duong",  show=(mode == _DATE_MODE_DUONG))
    dpg.configure_item("grp_date_canchi", show=(mode == _DATE_MODE_CANCHI))


def _build_input_panel() -> None:
    dpg.add_text(
        "INPUT   (Hào 6 = trên cùng  /  Hào 1 = dưới cùng)",
        color=_C_SUB,
        indent=4,
    )
    dpg.add_spacer(height=6)

    # --- Date mode selector ---------------------------------------------------
    dpg.add_radio_button(
        items=[_DATE_MODE_NOW, _DATE_MODE_DUONG, _DATE_MODE_CANCHI],
        tag="date_mode_radio",
        horizontal=True,
        default_value=_DATE_MODE_NOW,
        callback=lambda s, a, u: _on_date_mode_changed(cast(str, a)),
    )

    with dpg.group(tag="grp_date_duong", show=False, horizontal=True):
        dpg.add_text("Năm")
        dpg.add_input_int(tag="inp_year",  default_value=2026,
                          min_value=1900, max_value=2100, width=68, step=0)
        dpg.add_text("Tháng")
        dpg.add_input_int(tag="inp_month", default_value=1,
                          min_value=1, max_value=12, width=44, step=0)
        dpg.add_text("Ngày")
        dpg.add_input_int(tag="inp_day",   default_value=1,
                          min_value=1, max_value=31, width=44, step=0)
        dpg.add_checkbox(label="Sang ngày", tag="chk_sang_ngay")

    with dpg.group(tag="grp_date_canchi", show=False, horizontal=True):
        dpg.add_text("Ngày")
        dpg.add_combo(tag="cmb_nhat_can",   items=_CAN_ITEMS,
                      default_value=_CAN_ITEMS[0], width=72)
        dpg.add_combo(tag="cmb_nhat_chi",   items=_CHI_ITEMS,
                      default_value=_CHI_ITEMS[0], width=72)
        dpg.add_spacer(width=8)
        dpg.add_text("Tháng")
        dpg.add_combo(tag="cmb_nguyet_chi", items=_CHI_ITEMS,
                      default_value=_CHI_ITEMS[0], width=72)

    dpg.add_spacer(height=4)
    # -------------------------------------------------------------------------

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
        with dpg.group(horizontal=True, tag="grp_send_to_predict", show=False):
            dpg.add_spacer(width=8)
            _add_icon_if_exists("ico_send")
            dpg.add_button(
                label="Gửi sang Dự đoán",
                tag="btn_send_to_predict",
                callback=_on_send_to_predict,
                width=180,
                height=34,
            )


def _build_image_panel() -> None:
    with dpg.group(horizontal=True):
        with getattr(dpg, "child_window")(
            width=310,
            height=240,
            border=False,
            no_scrollbar=True,
            no_scroll_with_mouse=True,
        ):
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

        with getattr(dpg, "child_window")(
            width=-1,
            height=240,
            border=False,
            no_scrollbar=True,
            no_scroll_with_mouse=True,
        ):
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
        dpg.add_table_column(label="Hào", width_fixed=True, init_width_or_weight=42)
        dpg.add_table_column(label="T/Ứ", width_fixed=True, init_width_or_weight=68)
        dpg.add_table_column(label="Lục Thân", width_fixed=True, init_width_or_weight=95)
        dpg.add_table_column(label="Can Chi", width_fixed=True, init_width_or_weight=145)
        dpg.add_table_column(label="P.Thần", width_fixed=True, init_width_or_weight=80)
        dpg.add_table_column(label="T.K", width_fixed=True, init_width_or_weight=38)
        for display_hao in range(6, 0, -1):
            i = display_hao - 1
            with dpg.table_row():
                dpg.add_text("", tag=f"p_{i}_hao")
                dpg.add_text("", tag=f"p_{i}_the_ung", color=_C_THE)
                dpg.add_text("", tag=f"p_{i}_luc_than")
                dpg.add_text("", tag=f"p_{i}_can_chi")
                dpg.add_text("", tag=f"p_{i}_phuc_than", color=_C_SUB)
                dpg.add_text("", tag=f"p_{i}_tk")


def _build_table_trai() -> None:
    with dpg.table(tag="tbl_trai", width=-1, **_TBL_FLAGS):
        dpg.add_table_column(label="Lục Thân", width_fixed=True, init_width_or_weight=95)
        dpg.add_table_column(label="Can Chi", width_fixed=True, init_width_or_weight=145)
        dpg.add_table_column(label="Lục Thú", width_fixed=True, init_width_or_weight=95)
        dpg.add_table_column(label="T.K", width_fixed=True, init_width_or_weight=38)
        dpg.add_table_column(label="Hào", width_fixed=True, init_width_or_weight=42)
        for display_hao in range(6, 0, -1):
            i = display_hao - 1
            with dpg.table_row():
                dpg.add_text("", tag=f"t_{i}_luc_than")
                dpg.add_text("", tag=f"t_{i}_can_chi")
                dpg.add_text("", tag=f"t_{i}_luc_thu", color=_C_SUB)
                dpg.add_text("", tag=f"t_{i}_tk")
                dpg.add_text("", tag=f"t_{i}_hao")


def _build_table_vs_phai() -> None:
    with dpg.table(tag="tbl_vs_phai", width=-1, **_TBL_FLAGS):
        dpg.add_table_column(label="Hào", width_fixed=True, init_width_or_weight=145)
        dpg.add_table_column(label="V-S", width_fixed=True, init_width_or_weight=68)
        dpg.add_table_column(label="T.S-Ngày", width_fixed=True, init_width_or_weight=80)
        dpg.add_table_column(label="T.S-Tháng", width_fixed=True, init_width_or_weight=80)
        for display_hao in range(6, 0, -1):
            i = display_hao - 1
            with dpg.table_row():
                dpg.add_text("", tag=f"vsp_{i}_hao")
                dpg.add_text("", tag=f"vsp_{i}_vs")
                dpg.add_text("", tag=f"vsp_{i}_ts_ngay")
                dpg.add_text("", tag=f"vsp_{i}_ts_thang")


def _build_table_vs_trai() -> None:
    with dpg.table(tag="tbl_vs_trai", width=-1, **_TBL_FLAGS):
        dpg.add_table_column(label="Hào", width_fixed=True, init_width_or_weight=145)
        dpg.add_table_column(label="V-S", width_fixed=True, init_width_or_weight=68)
        dpg.add_table_column(label="T.S-Ngày", width_fixed=True, init_width_or_weight=80)
        dpg.add_table_column(label="T.S-Tháng", width_fixed=True, init_width_or_weight=80)
        for display_hao in range(6, 0, -1):
            i = display_hao - 1
            with dpg.table_row():
                dpg.add_text("", tag=f"vst_{i}_hao")
                dpg.add_text("", tag=f"vst_{i}_vs")
                dpg.add_text("", tag=f"vst_{i}_ts_ngay")
                dpg.add_text("", tag=f"vst_{i}_ts_thang")


def _build_an_que_tab() -> None:
    with dpg.group(horizontal=True):
        _add_icon_if_exists("ico_title")
        dpg.add_text("Test An Quẻ — Lục Hào Nạp Giáp", color=_C_HDR)
    dpg.add_separator()
    dpg.add_spacer(height=6)

    with dpg.group(horizontal=True):
        with getattr(dpg, "child_window")(
            width=400,
            height=330,
            border=False,
            no_scrollbar=True,
            no_scroll_with_mouse=True,
        ):
            _build_input_panel()
        with getattr(dpg, "child_window")(
            width=-1,
            height=330,
            border=False,
            no_scrollbar=True,
            no_scroll_with_mouse=True,
        ):
            _build_image_panel()

    dpg.add_separator()
    dpg.add_spacer(height=4)

    with dpg.group(horizontal=True):
        dpg.add_spacer(width=6)
        dpg.add_text("Nhật thần:   —", tag="lbl_nhat_than", color=_C_NHAT)
        dpg.add_spacer(width=30)
        dpg.add_text("Nguyệt lệnh: —", tag="lbl_nguyet_lenh", color=_C_NGUY)
        dpg.add_spacer(width=30)
        dpg.add_text("", tag="lbl_ngan", color=_C_NGAN)
    dpg.add_spacer(height=4)

    with dpg.group(horizontal=True):
        with getattr(dpg, "child_window")(
            width=534,
            height=225,
            border=True,
            no_scrollbar=True,
            no_scroll_with_mouse=True,
        ):
            _build_table_phai()
        dpg.add_spacer(width=4)
        with getattr(dpg, "child_window")(
            width=-1,
            height=225,
            border=True,
            no_scrollbar=True,
            no_scroll_with_mouse=True,
        ):
            _build_table_trai()

    dpg.add_spacer(height=4)

    with dpg.group(horizontal=True):
        with getattr(dpg, "child_window")(
            width=534,
            height=225,
            border=True,
            no_scrollbar=True,
            no_scroll_with_mouse=True,
        ):
            _build_table_vs_phai()
        dpg.add_spacer(width=4)
        with getattr(dpg, "child_window")(
            width=-1,
            height=225,
            border=True,
            no_scrollbar=True,
            no_scroll_with_mouse=True,
        ):
            _build_table_vs_trai()

    dpg.add_spacer(height=6)
    dpg.add_separator()

    with dpg.group(tag="error_group", show=False):
        dpg.add_spacer(height=4)
        dpg.add_text("", tag="err_short", color=_C_ERR, wrap=WIN_W - 30, indent=8)
        dpg.add_spacer(height=4)
        dpg.add_text("", tag="err_traceback", color=_C_TRACE, wrap=WIN_W - 30, indent=8)


def _build_predict_tab() -> None:
    global _all_steps

    try:
        loader = KnowledgeLoader(BETTING_KNOWLEDGE_DIR)
        _all_steps = loader.load_steps()
    except Exception:
        _all_steps = []

    dpg.add_text("Dự đoán Betting từ quẻ I Ching", color=_C_HDR)
    dpg.add_spacer(height=4)

    dpg.add_radio_button(
        items=["Từ An Quẻ", "Upload ảnh"],
        tag="predict_source_radio",
        horizontal=True,
        default_value="Từ An Quẻ",
        callback=lambda s, a, u: _apply_predict_source(cast(str, a)),
    )

    dpg.add_spacer(height=6)

    # --- LLM provider selector -----------------------------------------------
    with dpg.group(horizontal=True):
        dpg.add_text("Mô hình AI:", color=_C_LABEL)
        dpg.add_spacer(width=8)
        dpg.add_radio_button(
            items=["Gemini", "OpenAI"],
            tag="llm_provider_radio",
            horizontal=True,
            default_value="Gemini",
        )
    dpg.add_spacer(height=4)
    # -------------------------------------------------------------------------

    with dpg.group(tag="grp_predict_summary"):
        dpg.add_text("", tag="lbl_predict_badge")
        dpg.add_text("", tag="lbl_predict_summary_nhat")
        dpg.add_text("", tag="lbl_predict_summary_the_ung")
        dpg.add_text("", tag="lbl_predict_summary_dong")

    with dpg.group(tag="grp_predict_file", show=False):
        with dpg.group(horizontal=True):
            dpg.add_button(label="Chọn ảnh", callback=lambda: dpg.show_item("file_dialog_predict"))
            dpg.add_text("Chưa chọn file", tag="predict_file_label")

    dpg.add_spacer(height=8)

    with dpg.group(horizontal=True):
        dpg.add_text("Loại cược:")
        dpg.add_combo(
            tag="predict_mode_combo",
            items=list(_BETTING_MODES.keys()),
            default_value="Tất cả",
            width=200,
        )
        dpg.add_spacer(width=12)
        _add_icon_if_exists("ico_predict")
        dpg.add_button(
            label="Dự đoán",
            tag="predict_run_btn",
            callback=_on_predict_run_clicked,
            enabled=False,
            width=120,
        )

    dpg.add_text("Trạng thái: Đang chờ...", tag="predict_status")
    dpg.add_separator()

    with dpg.child_window(autosize_x=True, height=650, border=False):
        for step in _all_steps:
            with dpg.group(tag=f"pd_step_group_{step.step_id}", show=False):
                dpg.add_text(f"▌ Bước {step.step_id} — {step.topic}", color=(255, 215, 0))
                dpg.add_text("", tag=f"pd_step_text_{step.step_id}", wrap=WIN_W - 40)
                dpg.add_spacer(height=10)

        dpg.add_separator(tag="pd_synthesis_sep", show=False)
        dpg.add_text("══ TỔNG HỢP ══", tag="pd_synthesis_label", show=False, color=(100, 220, 255))
        dpg.add_text("", tag="pd_synthesis_text", wrap=WIN_W - 40, show=False)

        dpg.add_spacer(height=10)
        dpg.add_separator(tag="pd_verdict_sep", show=False)
        dpg.add_text("══ KẾT LUẬN ══", tag="pd_verdict_label", show=False, color=(255, 255, 255))
        dpg.add_spacer(height=6)
        dpg.add_text("", tag="pd_verdict_text", show=False)
        dpg.add_text("", tag="pd_verdict_sub", show=False)

    with dpg.file_dialog(
        tag="file_dialog_predict",
        directory_selector=False,
        show=False,
        callback=_on_predict_file_selected,
        width=700,
        height=400,
    ):
        dpg.add_file_extension(".png", color=(0, 255, 0, 255))
        dpg.add_file_extension(".jpg", color=(0, 255, 0, 255))
        dpg.add_file_extension(".jpeg", color=(0, 255, 0, 255))

    _refresh_predict_summary()
    _apply_predict_source(cast(str, dpg.get_value("predict_source_radio")))


def _build_ui() -> None:
    with dpg.window(
        label="I Ching",
        tag="main_window",
        width=WIN_W,
        height=WIN_H,
        no_close=True,
    ):
        with dpg.tab_bar(tag="main_tabs"):
            with dpg.tab(label="An Quẻ", tag="tab_an_que"):
                _build_an_que_tab()
            with dpg.tab(label="Dự Đoán", tag="tab_du_doan"):
                _build_predict_tab()


# -- Entry point ---------------------------------------------------------------
def main() -> None:
    dpg.create_context()
    _init_textures()
    _load_font()

    dpg.create_viewport(
        title="I Ching Unified App",
        width=WIN_W + 20,
        height=WIN_H + 40,
        resizable=True,
    )
    dpg.setup_dearpygui()
    _build_ui()

    if _large_font is not None and dpg.does_item_exist("pd_verdict_text"):
        dpg.bind_item_font("pd_verdict_text", _large_font)

    dpg.set_primary_window("main_window", True)
    dpg.show_viewport()
    dpg.start_dearpygui()
    dpg.destroy_context()


if __name__ == "__main__":
    main()
