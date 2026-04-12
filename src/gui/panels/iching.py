from __future__ import annotations

import asyncio
import threading
import uuid
from pathlib import Path
from typing import Any

import dearpygui.dearpygui as _dpg
from PIL import Image

from src.enrichment.grok_client import GrokClient
from src.enrichment.grok_llm_adapter import GrokLLMAdapter
from src.gui.event_bus import AppEventBus
from src.gui.panels.base import BasePanel
from src.iching._config import KNOWLEDGE_DIR
from src.iching.core.data_models import IChingResult
from src.iching.core.hexagram import prepare_hexagram
from src.iching.core.image_generator import create_hexagram_image
from src.iching.core.local_builder import an_que
from src.iching.filter import NonStreamingRAGChain
from src.iching.rag.chain import LLMClient
from src.iching.weighted_agents.market_lookup import PolymarketMarketLookup
from src.iching.weighted_agents.models import MatchInput
from src.iching.weighted_agents.polymarket_link import PolymarketLinkResolver, is_supported_polymarket_link
from src.iching.weighted_agents.runner import WeightedAgentsRunner

dpg: Any = _dpg

_BETTING_KNOWLEDGE_DIR: Path = KNOWLEDGE_DIR / "predict" / "betting"
_CASINO_STEP_IDS: set[str] = {
    "tong-quan",
    "tai-o-the-cung",
    "tai-o-ung-cung",
    "tai-dong-sinh-nguoi-khac",
    "quan-huynh-cung-dong",
}

_IMG_W = 200
_IMG_H = 200

_COLOR_INFO = (160, 160, 160)
_COLOR_OK = (123, 237, 159)
_COLOR_WARN = (255, 215, 0)
_COLOR_ERR = (247, 37, 133)
_COLOR_BUSY = (76, 201, 240)
_COLOR_VERDICT_YES = (60, 220, 100)
_COLOR_VERDICT_NO = (255, 80, 80)
_COLOR_VERDICT_UNKNOWN = (255, 215, 0)
_COLOR_DONG = (255, 140, 0)            # Orange — highlight moving line (text fallback)
_COLOR_CELL_DEFAULT = (220, 220, 220)  # Ivory white — default table cell color
_COLOR_DONG_BG = (210, 100, 0, 150)    # Deep orange background for moving-line rows
_COLOR_DONG_TEXT = (25, 15, 0)         # Dark text for contrast against orange background

# Tables that need moving-line row highlighting
_DONG_TABLES = ("iq_tbl_phai", "iq_tbl_trai", "iq_tbl_vs_phai", "iq_tbl_vs_trai")

_VS_LABEL: dict[str, str] = {
    "vuong": "Vu?ng",
    "tuong": "Tu?ng",
    "huu": "Huu",
    "tu": "Tù",
    "tu_": "T?",
}
_TS_LABEL: dict[str, str] = {
    "truong_sinh": "T.Sinh",
    "moc_duc": "M.D?c",
    "quan_dai": "Q.Ð?i",
    "lam_quan": "L.Quan",
    "de_vuong": "Ð.Vu?ng",
    "suy": "Suy",
    "benh": "B?nh",
    "tu_dia": "T?",
    "mo": "M?",
    "tuyet": "Tuy?t",
    "thai": "Thai",
    "duong": "Du?ng",
}

_HAO_TO_GROUP: dict[tuple[int, bool], str] = {
    (1, False): "NNS",
    (0, False): "NSS",
    (1, True): "SSS",
    (0, True): "NNN",
}


def _lines_to_grouped(lines: list[int], moving: list[bool]) -> list[str]:
    return [_HAO_TO_GROUP[(line_value, is_moving)] for line_value, is_moving in zip(lines, moving)]


def _lines_to_grouped_trai(lines: list[int], moving: list[bool]) -> list[str]:
    """Build grouped strings for the Derived Hexagram (Left Hexagram).

    Moving lines flip polarity but retain red coloring so the UI can easily
    identify the positions that have changed:
      - Moving Yang (1) ? Red Yin  (0, True): "NNN"
      - Moving Yin  (0) ? Red Yang (1, True): "SSS"
    Static lines remain unchanged (black).
    """
    grouped: list[str] = []
    for line_value, is_moving in zip(lines, moving):
        if is_moving:
            # Flip polarity, keep red to highlight the changed position
            grouped.append(_HAO_TO_GROUP[(1 - line_value, True)])
        else:
            grouped.append(_HAO_TO_GROUP[(line_value, False)])
    return grouped


def _image_to_texture_data(path: str) -> list[float]:
    with Image.open(path) as img:
        rgba = img.convert("RGBA")
        raw = rgba.tobytes()
    return [value / 255.0 for value in raw]


class _MatchAwareRAGChain(NonStreamingRAGChain):
    def __init__(self, *, match_context: str = "", **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self._match_context = match_context.strip()

    def _build_prompt(
        self,
        hexagram: IChingResult,
        topic_docs: str,
        step: Any,
        prior_context: str,
    ) -> str:
        base_prompt = super()._build_prompt(hexagram, topic_docs, step, prior_context)
        if not self._match_context:
            return base_prompt
        return f"=== NGỮ CẢNH TRẬN ĐẤU ===\n{self._match_context}\n\n{base_prompt}"

    async def _synthesize(self, hexagram: IChingResult, accumulated_context: str) -> str:
        if not self._match_context:
            return await super()._synthesize(hexagram, accumulated_context)
        context = f"=== NGỮ CẢNH TRẬN ĐẤU ===\n{self._match_context}\n\n{accumulated_context}"
        return await super()._synthesize(hexagram, context)


class IChingPanel(BasePanel):
    def __init__(
        self,
        bus: AppEventBus,
        gemini_client: LLMClient | None,
        grok_client: GrokClient | None,
        market_lookup: PolymarketMarketLookup | None = None,
        wa_runner: WeightedAgentsRunner | None = None,
    ) -> None:
        super().__init__(bus, tag="panel_iching")
        self._gemini_client = gemini_client
        self._grok_client = grok_client
        self._market_lookup = market_lookup
        self._wa_runner = wa_runner

        self._market_link = ""
        self._home_team = ""
        self._away_team = ""
        self._league = ""
        self._selected_team = ""
        self._current_result: IChingResult | None = None
        self._current_left_image_path = ""
        self._current_right_image_path = ""
        self._is_fetching_market = False
        self._is_analyzing = False
        self._wa_enabled = False
        # _is_wa_running is read/written only from the GUI thread
        # (DearPyGui callbacks + AppEventBus.drain() both execute on the main/GUI thread).
        # _wa_lock provides a defensive guard for the atomic check-and-set in
        # _on_an_que_clicked; if the drain model ever moves to a background thread
        # this lock will prevent a data race without further changes.
        self._wa_lock: threading.Lock = threading.Lock()
        self._is_wa_running = False
        self._subscriptions_bound = False

        # Persistent async event loop — avoids RuntimeError: Event loop is closed
        # when asyncio.run() closes the loop after each run and client objects (GeminiTextClient,
        # lazy asyncio.Lock) are still bound to the old loop on subsequent calls.
        self._loop: asyncio.AbstractEventLoop | None = None
        self._loop_lock = threading.Lock()
        self._loop_ready = threading.Event()
        self._loop_thread: threading.Thread | None = None

        self._bind_subscriptions()

    def build(self, visible: bool = True) -> None:
        self._ensure_textures()
        self._ensure_button_themes()
        with dpg.child_window(tag=self._tag, show=visible, border=False):
            dpg.add_text("I CHING - BÓI QU? TR?N Ð?U", color=(123, 237, 159))
            dpg.add_separator()
            self._build_match_section()
            dpg.add_spacer(height=8)
            self._build_hexagram_section()
            dpg.add_spacer(height=8)
            self._build_rag_section()
            dpg.add_spacer(height=8)
            self._build_weighted_agents_section()

        self.reset_match_section()
        self.reset_hexagram_section()
        self.reset_rag_section()
        self.reset_wa_section()
        self._update_fetch_button_state()

    def _build_match_section(self) -> None:
        dpg.add_text("TR?N Ð?U", color=(255, 214, 10))
        with dpg.group(horizontal=True):
            dpg.add_input_text(
                tag="iq_link_input",
                width=640,
                hint="https://polymarket.com/...",
                callback=self._on_market_link_changed,
            )
            dpg.add_button(
                label="L?y Tr?n",
                tag="iq_fetch_btn",
                callback=self._on_fetch_market_clicked,
                width=120,
            )
        self._bind_item_theme_if_possible("iq_fetch_btn", "iq_btn_theme_orange")
        dpg.add_text("Status: Chua co tran", tag="iq_match_status", color=_COLOR_INFO)

        with dpg.group(horizontal=True):
            dpg.add_checkbox(
                label="Team A",
                tag="iq_team_home",
                enabled=False,
                callback=self._on_home_team_toggled,
            )
            dpg.add_spacer(width=14)
            dpg.add_checkbox(
                label="Team B",
                tag="iq_team_away",
                enabled=False,
                callback=self._on_away_team_toggled,
            )

        dpg.add_checkbox(
            label="Weighted Agents",
            tag="iq_wa_toggle",
            default_value=False,
            enabled=self._wa_runner is not None,
            callback=self._on_wa_toggle,
        )
        if self._wa_runner is None and hasattr(dpg, "tooltip"):
            with dpg.tooltip("iq_wa_toggle"):
                dpg.add_text("Can cau hinh Grok/Gemini/Serp")

        dpg.add_text("Context: (khong co)", tag="iq_context_preview", color=_COLOR_INFO)
        with dpg.group(horizontal=True):
            dpg.add_button(
                label="An Qu?",
                tag="iq_an_que_btn",
                callback=self._on_an_que_clicked,
                width=140,
                height=34,
            )
        self._bind_item_theme_if_possible("iq_an_que_btn", "iq_btn_theme_orange")

    def _build_hexagram_section(self) -> None:
        with dpg.group(tag="iq_hexagram_section", show=False):
            dpg.add_separator()
            with dpg.group(horizontal=True):
                with dpg.child_window(width=350, height=320, border=False):
                    dpg.add_text("QU? PH?I", color=(200, 200, 255))
                    dpg.add_image("iq_tex_phai", tag="iq_img_phai", width=_IMG_W, height=_IMG_H)
                    dpg.add_text("", tag="iq_lbl_phai_cung", color=(100, 180, 255))
                    dpg.add_text("", tag="iq_lbl_phai_xunghop", color=(100, 180, 255))
                with dpg.child_window(width=-1, height=320, border=False):
                    dpg.add_text("QU? TRÁI", color=(200, 200, 255))
                    dpg.add_image("iq_tex_trai", tag="iq_img_trai", width=_IMG_W, height=_IMG_H)
                    dpg.add_text("", tag="iq_lbl_trai_cung", color=(100, 180, 255))
                    dpg.add_text("", tag="iq_lbl_trai_xunghop", color=(100, 180, 255))

            with dpg.group(horizontal=True):
                dpg.add_text("Nh?t th?n: --", tag="iq_lbl_nhat_than", color=(150, 220, 150))
                dpg.add_spacer(width=24)
                dpg.add_text("Nguy?t l?nh: --", tag="iq_lbl_nguyet_lenh", color=(130, 200, 220))
                dpg.add_spacer(width=24)
                dpg.add_text("Ngan Cung: --", tag="iq_lbl_ngan", color=(255, 160, 50))

            with dpg.group(horizontal=True):
                with dpg.child_window(width=560, height=220, border=True):
                    self._build_table_phai()
                with dpg.child_window(width=560, height=220, border=True):
                    self._build_table_trai()

            with dpg.group(horizontal=True):
                with dpg.child_window(width=560, height=220, border=True):
                    self._build_table_vs_phai()
                with dpg.child_window(width=560, height=220, border=True):
                    self._build_table_vs_trai()

    def _build_rag_section(self) -> None:
        with dpg.group(tag="iq_rag_section", show=False):
            dpg.add_separator()
            dpg.add_text("PHÂN TÍCH", color=(255, 214, 10))
            dpg.add_text("Context: (khong co)", tag="iq_rag_context", color=_COLOR_INFO)

            with dpg.table(
                header_row=False,
                policy=dpg.mvTable_SizingStretchProp,
                borders_innerV=True,
                borders_outerH=False,
                borders_outerV=False,
                borders_innerH=False,
                row_background=False,
                width=-1,
            ):
                dpg.add_table_column(init_width_or_weight=1.0)
                dpg.add_table_column(init_width_or_weight=1.0)
                with dpg.table_row():
                    with dpg.table_cell():
                        dpg.add_text("GEMINI", color=(123, 237, 159))
                        dpg.add_text("Status: Idle", tag="iq_gemini_status", color=_COLOR_INFO)
                        dpg.add_text("KHONG XAC DINH", tag="iq_gemini_verdict", color=_COLOR_VERDICT_UNKNOWN)
                        with dpg.child_window(tag="iq_gemini_text_box", height=260, border=True):
                            dpg.add_text("", tag="iq_gemini_text", wrap=480)
                    with dpg.table_cell():
                        dpg.add_text("GROK", color=(123, 237, 159))
                        dpg.add_text("Status: Idle", tag="iq_grok_status", color=_COLOR_INFO)
                        dpg.add_text("KHONG XAC DINH", tag="iq_grok_verdict", color=_COLOR_VERDICT_UNKNOWN)
                        with dpg.child_window(tag="iq_grok_text_box", height=260, border=True):
                            dpg.add_text("", tag="iq_grok_text", wrap=480)

    def _build_weighted_agents_section(self) -> None:
        with dpg.group(tag="iq_wa_section", show=False):
            dpg.add_separator()
            dpg.add_text("WEIGHTED AGENTS", color=(255, 214, 10))
            dpg.add_text("Status: Idle", tag="iq_wa_status", color=_COLOR_INFO)
            with dpg.table(
                header_row=False,
                policy=dpg.mvTable_SizingStretchProp,
                borders_innerV=False,
                borders_outerH=False,
                borders_outerV=False,
                borders_innerH=False,
                row_background=False,
                width=-1,
            ):
                dpg.add_table_column(init_width_or_weight=1.0)
                dpg.add_table_column(init_width_or_weight=0.08)
                dpg.add_table_column(init_width_or_weight=1.0)
                dpg.add_table_column(init_width_or_weight=0.08)
                dpg.add_table_column(init_width_or_weight=1.0)
                with dpg.table_row():
                    self._build_wa_source_card("grok", "Grok (60%)", "iq_wa_card_grok")
                    with dpg.table_cell():
                        dpg.add_spacer(width=8)
                    self._build_wa_source_card("gemini", "Gemini (20%)", "iq_wa_card_gemini")
                    with dpg.table_cell():
                        dpg.add_spacer(width=8)
                    self._build_wa_source_card("serp", "SerpAPI (20%)", "iq_wa_card_serp")

            dpg.add_text("Aggregate: --", tag="iq_wa_result_box", wrap=980)

    def _build_wa_source_card(self, source: str, title: str, card_tag: str) -> None:
        with dpg.table_cell():
            with dpg.child_window(tag=card_tag, border=True, height=150, no_scrollbar=True):
                dpg.add_text(title, color=(76, 201, 240))
                dpg.add_spacer(height=4)
                dpg.add_text("Winner: --", tag=f"iq_wa_{source}_winner")
                dpg.add_text("Confidence: --", tag=f"iq_wa_{source}_conf")
                dpg.add_text("Status: --", tag=f"iq_wa_{source}_status", color=_COLOR_INFO, wrap=260)

    def _build_table_phai(self) -> None:
        with dpg.table(
            tag="iq_tbl_phai",
            header_row=True,
            borders_innerH=True,
            borders_outerH=True,
            borders_innerV=True,
            borders_outerV=True,
            row_background=True,
            width=-1,
        ):
            dpg.add_table_column(label="Hào", width_fixed=True, init_width_or_weight=42)
            dpg.add_table_column(label="T/?", width_fixed=True, init_width_or_weight=64)
            dpg.add_table_column(label="L?c Th?n", width_fixed=True, init_width_or_weight=96)
            dpg.add_table_column(label="Can Chi", width_fixed=True, init_width_or_weight=130)
            dpg.add_table_column(label="P.Th?n", width_fixed=True, init_width_or_weight=80)
            dpg.add_table_column(label="T.K", width_fixed=True, init_width_or_weight=42)
            for display_hao in range(6, 0, -1):
                i = display_hao - 1
                with dpg.table_row():
                    dpg.add_text("", tag=f"iq_p_{i}_hao")
                    dpg.add_text("", tag=f"iq_p_{i}_the_ung")
                    dpg.add_text("", tag=f"iq_p_{i}_luc_than")
                    dpg.add_text("", tag=f"iq_p_{i}_can_chi")
                    dpg.add_text("", tag=f"iq_p_{i}_phuc_than")
                    dpg.add_text("", tag=f"iq_p_{i}_tk")

    def _build_table_trai(self) -> None:
        with dpg.table(
            tag="iq_tbl_trai",
            header_row=True,
            borders_innerH=True,
            borders_outerH=True,
            borders_innerV=True,
            borders_outerV=True,
            row_background=True,
            width=-1,
        ):
            dpg.add_table_column(label="L?c Th?n", width_fixed=True, init_width_or_weight=96)
            dpg.add_table_column(label="Can Chi", width_fixed=True, init_width_or_weight=130)
            dpg.add_table_column(label="L?c Thú", width_fixed=True, init_width_or_weight=96)
            dpg.add_table_column(label="T.K", width_fixed=True, init_width_or_weight=42)
            dpg.add_table_column(label="Hào", width_fixed=True, init_width_or_weight=42)
            for display_hao in range(6, 0, -1):
                i = display_hao - 1
                with dpg.table_row():
                    dpg.add_text("", tag=f"iq_t_{i}_luc_than")
                    dpg.add_text("", tag=f"iq_t_{i}_can_chi")
                    dpg.add_text("", tag=f"iq_t_{i}_luc_thu")
                    dpg.add_text("", tag=f"iq_t_{i}_tk")
                    dpg.add_text("", tag=f"iq_t_{i}_hao")

    def _build_table_vs_phai(self) -> None:
        with dpg.table(
            tag="iq_tbl_vs_phai",
            header_row=True,
            borders_innerH=True,
            borders_outerH=True,
            borders_innerV=True,
            borders_outerV=True,
            row_background=True,
            width=-1,
        ):
            dpg.add_table_column(label="Can Chi", width_fixed=True, init_width_or_weight=130)
            dpg.add_table_column(label="V-S", width_fixed=True, init_width_or_weight=60)
            dpg.add_table_column(label="T.S-Ngày", width_fixed=True, init_width_or_weight=80)
            dpg.add_table_column(label="TS-Tháng", width_fixed=True, init_width_or_weight=80)
            for display_hao in range(6, 0, -1):
                i = display_hao - 1
                with dpg.table_row():
                    dpg.add_text("", tag=f"iq_vsp_{i}_hao")
                    dpg.add_text("", tag=f"iq_vsp_{i}_vs")
                    dpg.add_text("", tag=f"iq_vsp_{i}_ts_ngay")
                    dpg.add_text("", tag=f"iq_vsp_{i}_ts_thang")

    def _build_table_vs_trai(self) -> None:
        with dpg.table(
            tag="iq_tbl_vs_trai",
            header_row=True,
            borders_innerH=True,
            borders_outerH=True,
            borders_innerV=True,
            borders_outerV=True,
            row_background=True,
            width=-1,
        ):
            dpg.add_table_column(label="Can Chi", width_fixed=True, init_width_or_weight=130)
            dpg.add_table_column(label="V-S", width_fixed=True, init_width_or_weight=60)
            dpg.add_table_column(label="T.S-Ngày", width_fixed=True, init_width_or_weight=80)
            dpg.add_table_column(label="TS-Tháng", width_fixed=True, init_width_or_weight=80)
            for display_hao in range(6, 0, -1):
                i = display_hao - 1
                with dpg.table_row():
                    dpg.add_text("", tag=f"iq_vst_{i}_hao")
                    dpg.add_text("", tag=f"iq_vst_{i}_vs")
                    dpg.add_text("", tag=f"iq_vst_{i}_ts_ngay")
                    dpg.add_text("", tag=f"iq_vst_{i}_ts_thang")

    def _ensure_textures(self) -> None:
        if dpg.does_item_exist("iq_tex_phai") and dpg.does_item_exist("iq_tex_trai"):
            return
        blank = [0.0] * (_IMG_W * _IMG_H * 4)
        with dpg.texture_registry(tag="iq_texture_registry"):
            dpg.add_dynamic_texture(_IMG_W, _IMG_H, blank, tag="iq_tex_phai")
            dpg.add_dynamic_texture(_IMG_W, _IMG_H, blank, tag="iq_tex_trai")

    def _ensure_button_themes(self) -> None:
        if dpg.does_item_exist("iq_btn_theme_orange"):
            return
        if not all(
            hasattr(dpg, attr)
            for attr in ("theme", "theme_component", "add_theme_color", "mvThemeCol_Button")
        ):
            return
        mv_button = getattr(dpg, "mvButton", 0)
        mv_theme_col_text = getattr(dpg, "mvThemeCol_Text", 0)
        with dpg.theme(tag="iq_btn_theme_orange"):
            with dpg.theme_component(mv_button):
                dpg.add_theme_color(dpg.mvThemeCol_Button, (255, 140, 0, 255))
                dpg.add_theme_color(dpg.mvThemeCol_ButtonHovered, (255, 165, 0, 255))
                dpg.add_theme_color(dpg.mvThemeCol_ButtonActive, (200, 100, 0, 255))
                dpg.add_theme_color(mv_theme_col_text, (0, 0, 0, 255))

    def _bind_item_theme_if_possible(self, item_tag: str, theme_tag: str) -> None:
        if not hasattr(dpg, "bind_item_theme"):
            return
        if not dpg.does_item_exist(item_tag):
            return
        if not dpg.does_item_exist(theme_tag):
            return
        dpg.bind_item_theme(item_tag, theme_tag)

    def _bind_subscriptions(self) -> None:
        if self._subscriptions_bound:
            return
        self._bus.subscribe("ICHING_MARKET_FETCH_SUCCESS", self._on_market_fetch_success)
        self._bus.subscribe("ICHING_MARKET_FETCH_ERROR", self._on_market_fetch_error)
        self._bus.subscribe("ICHING_MARKET_FETCH_FINISHED", self._on_market_fetch_finished)
        self._bus.subscribe("ICHING_HEXAGRAM_READY", self._on_hexagram_ready)
        self._bus.subscribe("ICHING_MODEL_RESULT", self._on_model_result)
        self._bus.subscribe("ICHING_LLM_UNAVAILABLE", self._on_llm_unavailable)
        self._bus.subscribe("ICHING_ANALYSIS_ERROR", self._on_analysis_error)
        self._bus.subscribe("ICHING_ANALYSIS_FINISHED", self._on_analysis_finished)
        self._bus.subscribe("IQ_WA_STARTED", self._on_wa_started)
        self._bus.subscribe("IQ_WA_SOURCE_DONE", self._on_wa_source_done)
        self._bus.subscribe("IQ_WA_PREDICTION", self._on_wa_prediction)
        self._bus.subscribe("IQ_WA_ERROR", self._on_wa_error)
        self._subscriptions_bound = True

    # ------------------------------------------------------------------
    # Persistent async event loop
    # ------------------------------------------------------------------

    def _ensure_async_loop(self) -> asyncio.AbstractEventLoop:
        """Return the running event loop, creating a new one if it does not exist or has been closed."""
        with self._loop_lock:
            loop = self._loop
            thread = self._loop_thread
            if loop is not None and not loop.is_closed() and thread is not None and thread.is_alive():
                return loop

            self._loop_ready.clear()
            self._loop_thread = threading.Thread(
                target=self._loop_thread_entry,
                daemon=True,
                name="iching-panel-async-loop",
            )
            self._loop_thread.start()

        if not self._loop_ready.wait(timeout=2.0):
            raise RuntimeError("IChingPanel async loop failed to start")

        loop = self._loop
        if loop is None or loop.is_closed():
            raise RuntimeError("IChingPanel async loop unavailable")
        return loop

    def _loop_thread_entry(self) -> None:
        try:
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)
            self._loop = loop
            self._loop_ready.set()
            loop.run_forever()
        except Exception:
            self._loop = None
            self._loop_ready.set()

    # ------------------------------------------------------------------
    # Row highlight helpers
    # ------------------------------------------------------------------

    def _set_dong_row_highlight(self, hao_number: int, is_dong: bool) -> None:
        """Highlight or unhighlight a moving-line row across all 4 tables.

        Rows are built in display order from line 6 down to line 1, so:
          row_index = 6 - hao_number  (line 6 ? row 0, line 1 ? row 5)
        """
        if not hasattr(dpg, "highlight_table_row") or not hasattr(dpg, "unhighlight_table_row"):
            return
        row_idx = 6 - hao_number
        for table_tag in _DONG_TABLES:
            if not dpg.does_item_exist(table_tag):
                continue
            if is_dong:
                dpg.highlight_table_row(table_tag, row_idx, _COLOR_DONG_BG)
            else:
                dpg.unhighlight_table_row(table_tag, row_idx)

    def _clear_all_dong_highlights(self) -> None:
        """Remove all row highlights from the 4 tables (called on reset)."""
        if not hasattr(dpg, "unhighlight_table_row"):
            return
        for table_tag in _DONG_TABLES:
            if not dpg.does_item_exist(table_tag):
                continue
            for row_idx in range(6):
                dpg.unhighlight_table_row(table_tag, row_idx)

    def reset_match_section(self) -> None:
        self._home_team = ""
        self._away_team = ""
        self._league = ""
        self._selected_team = ""
        self._set_text_value("iq_match_status", "Status: Chua co tran")
        self._set_text_color("iq_match_status", _COLOR_INFO)
        self._set_text_value("iq_context_preview", "Context: (khong co)")
        self._set_text_value("iq_rag_context", "Context: (khong co)")
        self._set_text_value("iq_team_home", False)
        self._set_text_value("iq_team_away", False)
        if dpg.does_item_exist("iq_team_home"):
            dpg.configure_item("iq_team_home", label="Team A", enabled=False)
        if dpg.does_item_exist("iq_team_away"):
            dpg.configure_item("iq_team_away", label="Team B", enabled=False)
        self._sync_team_checkbox_lock()

    def reset_hexagram_section(self) -> None:
        self._current_result = None
        self._current_left_image_path = ""
        self._current_right_image_path = ""
        if dpg.does_item_exist("iq_hexagram_section"):
            dpg.configure_item("iq_hexagram_section", show=False)
        self._set_text_value("iq_lbl_nhat_than", "Nh?t th?n: --")
        self._set_text_value("iq_lbl_nguyet_lenh", "Nguy?t l?nh: --")
        self._set_text_value("iq_lbl_ngan", "Ngan Cung: --")
        self._set_text_value("iq_lbl_phai_cung", "")
        self._set_text_value("iq_lbl_phai_xunghop", "")
        self._set_text_value("iq_lbl_trai_cung", "")
        self._set_text_value("iq_lbl_trai_xunghop", "")
        self._clear_all_dong_highlights()
        for i in range(6):
            for col in ("hao", "the_ung", "luc_than", "can_chi", "phuc_than", "tk"):
                self._set_text_value(f"iq_p_{i}_{col}", "")
                self._set_text_color(f"iq_p_{i}_{col}", _COLOR_CELL_DEFAULT)
            for col in ("luc_than", "can_chi", "luc_thu", "tk", "hao"):
                self._set_text_value(f"iq_t_{i}_{col}", "")
                self._set_text_color(f"iq_t_{i}_{col}", _COLOR_CELL_DEFAULT)
            for col in ("hao", "vs", "ts_ngay", "ts_thang"):
                self._set_text_value(f"iq_vsp_{i}_{col}", "")
                self._set_text_value(f"iq_vst_{i}_{col}", "")
                self._set_text_color(f"iq_vsp_{i}_{col}", _COLOR_CELL_DEFAULT)
                self._set_text_color(f"iq_vst_{i}_{col}", _COLOR_CELL_DEFAULT)

    def reset_rag_section(self) -> None:
        if dpg.does_item_exist("iq_rag_section"):
            dpg.configure_item("iq_rag_section", show=False)
        self._set_text_value("iq_gemini_status", "Status: Idle")
        self._set_text_value("iq_grok_status", "Status: Idle")
        self._set_text_color("iq_gemini_status", _COLOR_INFO)
        self._set_text_color("iq_grok_status", _COLOR_INFO)
        self._set_text_value("iq_gemini_text", "")
        self._set_text_value("iq_grok_text", "")
        self._render_verdict("gemini", "UNKNOWN")
        self._render_verdict("grok", "UNKNOWN")

    def reset_wa_section(self) -> None:
        # NOTE: _is_wa_running is NOT reset here intentionally.
        # Callers that want to clear the running flag must do so explicitly
        # (e.g. _on_wa_toggle when toggling OFF, or _on_wa_prediction/error on completion).
        # This prevents the double-assignment bug where setting True → reset() → True again.
        self._set_text_value("iq_wa_status", "Status: Idle")
        self._set_text_color("iq_wa_status", _COLOR_INFO)
        self._set_text_value("iq_wa_result_box", "Aggregate: --")
        for source in ("grok", "gemini", "serp"):
            self._set_text_value(f"iq_wa_{source}_winner", "Winner: --")
            self._set_text_value(f"iq_wa_{source}_conf", "Confidence: --")
            self._set_text_value(f"iq_wa_{source}_status", "Status: --")
            self._set_text_color(f"iq_wa_{source}_status", _COLOR_INFO)
        if dpg.does_item_exist("iq_wa_section"):
            dpg.configure_item("iq_wa_section", show=self._wa_enabled)

    def _on_market_link_changed(self, _sender: Any, _app_data: Any) -> None:
        self._update_fetch_button_state()

    def _update_fetch_button_state(self) -> None:
        if dpg.does_item_exist("iq_fetch_btn"):
            dpg.configure_item("iq_fetch_btn", enabled=True)

    def _on_fetch_market_clicked(self, _sender: Any, _app_data: Any) -> None:
        if self._is_fetching_market:
            return
        link = str(dpg.get_value("iq_link_input") or "").strip()
        self._market_link = link
        if not link:
            self._set_text_value("iq_match_status", "Status: Vui long nhap link Polymarket")
            self._set_text_color("iq_match_status", _COLOR_WARN)
            self._update_fetch_button_state()
            return
        if not is_supported_polymarket_link(link):
            self._set_text_value("iq_match_status", "Status: Link không h?p l?")
            self._set_text_color("iq_match_status", _COLOR_WARN)
            self._update_fetch_button_state()
            return

        self._is_fetching_market = True
        self._set_text_value("iq_match_status", "Status: Ðang l?y thông tin tr?n d?u...")
        self._set_text_color("iq_match_status", _COLOR_BUSY)
        self._update_fetch_button_state()

        thread = threading.Thread(target=lambda: self._run_fetch_market(link), daemon=True)
        thread.start()

    def _run_fetch_market(self, link: str) -> None:
        try:
            loop = self._ensure_async_loop()
            resolver = PolymarketLinkResolver(timeout=10.0)
            market = asyncio.run_coroutine_threadsafe(resolver.resolve(link), loop).result(timeout=30.0)
            match_input = MatchInput(
                raw=f"{market.home_team} vs {market.away_team} / {market.league}",
                home_team=market.home_team,
                away_team=market.away_team,
                league=market.league,
                slug=market.slug,
            )
            if self._market_lookup is not None:
                asyncio.run_coroutine_threadsafe(self._market_lookup.lookup(match_input), loop).result(timeout=15.0)
            self._bus.publish(
                "ICHING_MARKET_FETCH_SUCCESS",
                {
                    "home_team": market.home_team,
                    "away_team": market.away_team,
                    "league": market.league,
                },
            )
        except Exception as exc:
            self._bus.publish("ICHING_MARKET_FETCH_ERROR", {"error": f"{type(exc).__name__}: {exc}"})
        finally:
            self._bus.publish("ICHING_MARKET_FETCH_FINISHED", None)

    def _on_market_fetch_success(self, payload: Any) -> None:
        data = self._payload_dict(payload)
        self._home_team = str(data.get("home_team") or "").strip()
        self._away_team = str(data.get("away_team") or "").strip()
        self._league = str(data.get("league") or "").strip()
        self._selected_team = ""

        self._set_text_value("iq_team_home", False)
        self._set_text_value("iq_team_away", False)
        if dpg.does_item_exist("iq_team_home"):
            dpg.configure_item("iq_team_home", label=self._home_team or "Team A", enabled=bool(self._home_team))
        if dpg.does_item_exist("iq_team_away"):
            dpg.configure_item("iq_team_away", label=self._away_team or "Team B", enabled=bool(self._away_team))
        self._sync_team_checkbox_lock()

        self._set_text_value("iq_match_status", "Status: Ðã l?y du?c tr?n d?u")
        self._set_text_color("iq_match_status", _COLOR_OK)
        self._set_text_value("iq_context_preview", "Context: (chua chon doi)")
        self._set_text_value("iq_rag_context", "Context: (chua chon doi)")

    def _on_market_fetch_error(self, payload: Any) -> None:
        data = self._payload_dict(payload)
        error = str(data.get("error") or "Không th? l?y thông tin tr?n d?u")
        self._set_text_value("iq_match_status", f"Status: L?i - {error}")
        self._set_text_color("iq_match_status", _COLOR_ERR)

    def _on_market_fetch_finished(self, _payload: Any) -> None:
        self._is_fetching_market = False
        self._update_fetch_button_state()

    def _on_home_team_toggled(self, _sender: Any, _app_data: Any) -> None:
        home_checked = bool(_app_data) if _app_data is not None else bool(dpg.get_value("iq_team_home"))
        self._set_text_value("iq_team_home", home_checked)
        if home_checked:
            self._set_text_value("iq_team_away", False)
            self._selected_team = self._home_team
        elif self._selected_team == self._home_team:
            self._selected_team = ""
        self._sync_team_checkbox_lock()
        self._refresh_context_preview()

    def _on_away_team_toggled(self, _sender: Any, _app_data: Any) -> None:
        away_checked = bool(_app_data) if _app_data is not None else bool(dpg.get_value("iq_team_away"))
        self._set_text_value("iq_team_away", away_checked)
        if away_checked:
            self._set_text_value("iq_team_home", False)
            self._selected_team = self._away_team
        elif self._selected_team == self._away_team:
            self._selected_team = ""
        self._sync_team_checkbox_lock()
        self._refresh_context_preview()

    def _on_wa_toggle(self, _sender: Any, _app_data: Any) -> None:
        self._wa_enabled = bool(_app_data)
        if dpg.does_item_exist("iq_wa_section"):
            dpg.configure_item("iq_wa_section", show=self._wa_enabled)
        if not self._wa_enabled:
            self._is_wa_running = False  # explicitly clear flag when user disables WA
            self.reset_wa_section()

    def _sync_team_checkbox_lock(self) -> None:
        home_checked = bool(dpg.get_value("iq_team_home")) if dpg.does_item_exist("iq_team_home") else False
        away_checked = bool(dpg.get_value("iq_team_away")) if dpg.does_item_exist("iq_team_away") else False

        # Do not allow both checkboxes checked at the same time; prioritize the most recently selected team.
        if home_checked and away_checked:
            if self._selected_team == self._away_team and self._away_team:
                home_checked = False
                self._set_text_value("iq_team_home", False)
            else:
                away_checked = False
                self._set_text_value("iq_team_away", False)

        if home_checked:
            self._selected_team = self._home_team
        elif away_checked:
            self._selected_team = self._away_team
        else:
            self._selected_team = ""

        home_enabled = bool(self._home_team) and not away_checked
        away_enabled = bool(self._away_team) and not home_checked

        if dpg.does_item_exist("iq_team_home"):
            dpg.configure_item("iq_team_home", enabled=home_enabled)
        if dpg.does_item_exist("iq_team_away"):
            dpg.configure_item("iq_team_away", enabled=away_enabled)

    def _refresh_context_preview(self) -> None:
        context = self._build_match_context()
        if context:
            self._set_text_value("iq_context_preview", f"Context: {context}")
            self._set_text_value("iq_rag_context", f"Context: {context}")
        elif self._home_team and self._away_team:
            self._set_text_value("iq_context_preview", "Context: (chua chon doi)")
            self._set_text_value("iq_rag_context", "Context: (chua chon doi)")
        else:
            self._set_text_value("iq_context_preview", "Context: (khong co)")
            self._set_text_value("iq_rag_context", "Context: (khong co)")

    def _build_match_context(self) -> str:
        if not self._home_team or not self._away_team or not self._selected_team:
            return ""
        return f"Tran: {self._home_team} vs {self._away_team}. Doi phan tich: {self._selected_team}."

    def _on_an_que_clicked(self, _sender: Any, _app_data: Any) -> None:
        if self._is_analyzing:
            return
        self._is_analyzing = True
        dpg.configure_item("iq_an_que_btn", enabled=False)
        self._set_text_value("iq_match_status", "Status: Ðang an qu?...")
        self._set_text_color("iq_match_status", _COLOR_BUSY)
        self.reset_hexagram_section()
        self.reset_rag_section()

        # Weighted Agents pipeline runs in PARALLEL with I-Ching — they are independent.
        # I-Ching always runs (below). WA only runs when toggle is ON and runner is ready.
        # Both pipelines publish to separate event slots; results render independently.
        _wa_acquired = False
        runner = self._wa_runner
        if self._wa_enabled and runner is not None and self._home_team and self._away_team:
            # Atomic check-and-set under lock prevents double-trigger on fast clicks.
            _wa_acquired = self._wa_lock.acquire(blocking=False)

        if _wa_acquired:
            assert runner is not None
            try:
                self._is_wa_running = True
                if dpg.does_item_exist("iq_wa_section"):
                    dpg.configure_item("iq_wa_section", show=True)
                self.reset_wa_section()       # pure UI reset — does NOT touch _is_wa_running
                self._is_wa_running = True    # reassert after UI reset (reset_wa_section is UI-only)
                started = runner.run_in_thread(
                    home_team=self._home_team,
                    away_team=self._away_team,
                    league=self._league,
                )
                if not started:
                    self._is_wa_running = False
                    self._wa_lock.release()
                    self._set_text_value("iq_wa_status", "Status: Runner is busy")
                    self._set_text_color("iq_wa_status", _COLOR_WARN)
                # Lock is released by _on_wa_prediction or _on_wa_error when pipeline finishes.
            except Exception:
                self._is_wa_running = False
                self._wa_lock.release()
                raise

        # I-Ching pipeline always runs regardless of WA toggle state.
        match_context = self._build_match_context()
        thread = threading.Thread(target=lambda: self._run_an_que_pipeline(match_context), daemon=True)
        thread.start()

    def _run_an_que_pipeline(self, match_context: str) -> None:
        try:
            line_info = prepare_hexagram()
            lines = [1 if bool(line.get("is_solid")) else 0 for line in line_info]
            moving = [bool(line.get("is_red")) for line in line_info]
            result = an_que(lines, moving)

            token = uuid.uuid4().hex
            phai_path = create_hexagram_image(
                _lines_to_grouped(lines, moving),
                filename=f"iq_hex_phai_{token}.png",
            )
            phai_texture = _image_to_texture_data(phai_path)

            trai_path = create_hexagram_image(
                _lines_to_grouped_trai(lines, moving),
                filename=f"iq_hex_trai_{token}.png",
            )
            trai_texture = _image_to_texture_data(trai_path)

            self._bus.publish(
                "ICHING_HEXAGRAM_READY",
                {
                    "result": result,
                    "match_context": match_context,
                    "left_image_path": phai_path,
                    "right_image_path": trai_path,
                    "left_texture": phai_texture,
                    "right_texture": trai_texture,
                },
            )

            if self._gemini_client is None and self._grok_client is None:
                self._bus.publish("ICHING_LLM_UNAVAILABLE", None)
                return

            loop = self._ensure_async_loop()
            asyncio.run_coroutine_threadsafe(
                self._run_dual_pipeline(result, match_context), loop
            ).result()
        except Exception as exc:
            self._bus.publish(
                "ICHING_ANALYSIS_ERROR",
                {"stage": "an_que", "error": f"{type(exc).__name__}: {exc}"},
            )
        finally:
            self._bus.publish("ICHING_ANALYSIS_FINISHED", None)

    async def _run_dual_pipeline(self, result: IChingResult, match_context: str) -> None:
        jobs: list[tuple[str, Any]] = []

        if self._gemini_client is not None:
            gemini_chain = _MatchAwareRAGChain(
                knowledge_dir=_BETTING_KNOWLEDGE_DIR,
                llm_client=self._gemini_client,
                base_knowledge_dir=KNOWLEDGE_DIR,
                allowed_step_ids=_CASINO_STEP_IDS,
                match_context=match_context,
            )
            jobs.append(("gemini", self._run_single_pipeline("gemini", gemini_chain, result, match_context)))

        if self._grok_client is not None:
            grok_chain = _MatchAwareRAGChain(
                knowledge_dir=_BETTING_KNOWLEDGE_DIR,
                llm_client=GrokLLMAdapter(self._grok_client),
                base_knowledge_dir=KNOWLEDGE_DIR,
                allowed_step_ids=_CASINO_STEP_IDS,
                match_context=match_context,
            )
            jobs.append(("grok", self._run_single_pipeline("grok", grok_chain, result, match_context)))

        if not jobs:
            return

        outcomes = await asyncio.gather(*(job for _, job in jobs), return_exceptions=True)
        for (model, _), outcome in zip(jobs, outcomes):
            if isinstance(outcome, Exception):
                self._bus.publish(
                    "ICHING_MODEL_RESULT",
                    {
                        "model": model,
                        "error": f"{type(outcome).__name__}: {outcome}",
                        "final_interpretation": "",
                        "verdict": "UNKNOWN",
                    },
                )
            else:
                self._bus.publish("ICHING_MODEL_RESULT", outcome)

    async def _run_single_pipeline(
        self,
        model: str,
        chain: _MatchAwareRAGChain,
        result: IChingResult,
        match_context: str,
    ) -> dict[str, Any]:
        chain_result = await chain.run(result)
        try:
            verdict = await self._request_verdict(
                chain=chain,
                final_interpretation=chain_result.final_interpretation,
                match_context=match_context,
            )
        except Exception:
            verdict = "UNKNOWN"
        return {
            "model": model,
            "error": None,
            "final_interpretation": chain_result.final_interpretation,
            "verdict": verdict,
        }

    async def _request_verdict(
        self,
        *,
        chain: _MatchAwareRAGChain,
        final_interpretation: str,
        match_context: str,
    ) -> str:
        context_part = f" cho tr?n {match_context}" if match_context else ""
        verdict_prompt = (
            "D?a trên phân tích qu? I Ching du?i dây"
            f"{context_part}, hay dua ra ket luan CUOI CUNG:\n\n"
            f"{final_interpretation}\n\n"
            "Chi tra loi dung 1 tu: YES hoac NO."
        )
        raw = await chain.complete(verdict_prompt)
        return "YES" if "YES" in raw.upper() else "NO"

    def _on_hexagram_ready(self, payload: Any) -> None:
        data = self._payload_dict(payload)
        result = data.get("result")
        if not isinstance(result, IChingResult):
            return
        self._current_result = result
        self._current_left_image_path = str(data.get("left_image_path") or "")
        self._current_right_image_path = str(data.get("right_image_path") or "")

        left_texture = data.get("left_texture")
        right_texture = data.get("right_texture")
        if isinstance(left_texture, list):
            dpg.set_value("iq_tex_phai", left_texture)
        if isinstance(right_texture, list):
            dpg.set_value("iq_tex_trai", right_texture)

        self._render_result(result)
        dpg.configure_item("iq_hexagram_section", show=True)
        dpg.configure_item("iq_rag_section", show=True)
        self._set_text_value("iq_match_status", "Status: Ðã an qu?, dang phân tích...")
        self._set_text_color("iq_match_status", _COLOR_BUSY)

        match_context = str(data.get("match_context") or "")
        if match_context:
            self._set_text_value("iq_rag_context", f"Context: {match_context}")
            self._set_text_value("iq_context_preview", f"Context: {match_context}")
        else:
            self._set_text_value("iq_rag_context", "Context: (khong co)")
            self._set_text_value("iq_context_preview", "Context: (khong co)")

        if self._gemini_client is None:
            self._set_text_value("iq_gemini_status", "Status: Chua c?u hình Gemini API")
            self._set_text_color("iq_gemini_status", _COLOR_WARN)
            self._set_text_value("iq_gemini_text", "Chua c?u hình Gemini API.")
            self._render_verdict("gemini", "UNKNOWN")
        else:
            self._set_text_value("iq_gemini_status", "Status: Ðang ch?y pipeline...")
            self._set_text_color("iq_gemini_status", _COLOR_BUSY)
            self._set_text_value("iq_gemini_text", "")
            self._render_verdict("gemini", "UNKNOWN")

        if self._grok_client is None:
            self._set_text_value("iq_grok_status", "Status: Chua c?u hình Grok API")
            self._set_text_color("iq_grok_status", _COLOR_WARN)
            self._set_text_value("iq_grok_text", "Chua c?u hình Grok API.")
            self._render_verdict("grok", "UNKNOWN")
        else:
            self._set_text_value("iq_grok_status", "Status: Ðang ch?y pipeline...")
            self._set_text_color("iq_grok_status", _COLOR_BUSY)
            self._set_text_value("iq_grok_text", "")
            self._render_verdict("grok", "UNKNOWN")

    def _on_model_result(self, payload: Any) -> None:
        data = self._payload_dict(payload)
        model = str(data.get("model") or "").lower()
        if model not in {"gemini", "grok"}:
            return

        status_tag = f"iq_{model}_status"
        text_tag = f"iq_{model}_text"
        error = data.get("error")
        if error:
            self._set_text_value(status_tag, f"Status: L?i - {error}")
            self._set_text_color(status_tag, _COLOR_ERR)
            self._set_text_value(text_tag, f"L?i k?t n?i {model.capitalize()}: {error}")
            self._render_verdict(model, "UNKNOWN")
            return

        final_interpretation = str(data.get("final_interpretation") or "")
        verdict = str(data.get("verdict") or "UNKNOWN").upper()
        self._set_text_value(status_tag, "Status: Hoàn t?t...")
        self._set_text_color(status_tag, _COLOR_OK)
        self._set_text_value(text_tag, final_interpretation)
        self._render_verdict(model, verdict)

    def _on_wa_started(self, _payload: Any) -> None:
        if dpg.does_item_exist("iq_wa_section"):
            dpg.configure_item("iq_wa_section", show=True)
        self._set_text_value("iq_wa_status", "Status: Running weighted agents...")
        self._set_text_color("iq_wa_status", _COLOR_BUSY)

    def _on_wa_source_done(self, payload: Any) -> None:
        data = self._payload_dict(payload)
        source = str(data.get("source") or "").lower().strip()
        if source not in {"grok", "gemini", "serp"}:
            return

        winner = str(data.get("predicted_winner") or "--")
        confidence_raw = data.get("confidence")
        try:
            confidence = float(confidence_raw) if confidence_raw is not None else None
        except (TypeError, ValueError):
            confidence = None
        error = str(data.get("error") or "").strip()

        self._set_text_value(f"iq_wa_{source}_winner", f"Winner: {winner}")
        self._set_text_value(
            f"iq_wa_{source}_conf",
            f"Confidence: {confidence:.0%}" if confidence is not None else "Confidence: --",
        )
        if error:
            self._set_text_value(f"iq_wa_{source}_status", f"Status: Error - {error}")
            self._set_text_color(f"iq_wa_{source}_status", _COLOR_ERR)
        else:
            self._set_text_value(f"iq_wa_{source}_status", "Status: Done")
            self._set_text_color(f"iq_wa_{source}_status", _COLOR_OK)

    def _on_wa_prediction(self, payload: Any) -> None:
        data = self._payload_dict(payload)
        team = str(data.get("recommended_team") or "--")
        agreement = str(data.get("sources_agreement") or "--")
        score_raw = data.get("weighted_score")
        try:
            score = float(score_raw) if score_raw is not None else None
        except (TypeError, ValueError):
            score = None

        score_text = f"{score:.0%}" if score is not None else "--"
        self._set_text_value("iq_wa_result_box", f"Aggregate: {team} ({score_text}) | agreement={agreement}")
        self._set_text_value("iq_wa_status", "Status: Completed")
        self._set_text_color("iq_wa_status", _COLOR_OK)
        self._is_wa_running = False
        if self._wa_lock.locked():
            self._wa_lock.release()

    def _on_wa_error(self, payload: Any) -> None:
        data = self._payload_dict(payload)
        error = str(data.get("error") or "Unknown weighted-agents error")
        self._set_text_value("iq_wa_status", f"Status: Error - {error}")
        self._set_text_color("iq_wa_status", _COLOR_ERR)
        self._set_text_value("iq_wa_result_box", f"Aggregate: ERROR - {error}")
        self._is_wa_running = False
        if self._wa_lock.locked():
            self._wa_lock.release()

    def _on_llm_unavailable(self, _payload: Any) -> None:
        dpg.configure_item("iq_rag_section", show=True)
        self._set_text_value("iq_gemini_status", "Status: Chua c?u hình LLM")
        self._set_text_value("iq_grok_status", "Status: Chua c?u hình LLM")
        self._set_text_color("iq_gemini_status", _COLOR_WARN)
        self._set_text_color("iq_grok_status", _COLOR_WARN)
        self._set_text_value("iq_gemini_text", "H? th?ng chua c?u hình Gemini/Grok.")
        self._set_text_value("iq_grok_text", "H? th?ng chua c?u hình Gemini/Grok.")
        self._render_verdict("gemini", "UNKNOWN")
        self._render_verdict("grok", "UNKNOWN")

    def _on_analysis_error(self, payload: Any) -> None:
        data = self._payload_dict(payload)
        stage = str(data.get("stage") or "an_que")
        error = str(data.get("error") or "Không xác d?nh")
        self._set_text_value("iq_match_status", f"Status: L?i {stage} - {error}")
        self._set_text_color("iq_match_status", _COLOR_ERR)

    def _on_analysis_finished(self, _payload: Any) -> None:
        self._is_analyzing = False
        if dpg.does_item_exist("iq_an_que_btn"):
            dpg.configure_item("iq_an_que_btn", enabled=True)
        if not self._current_result and dpg.does_item_exist("iq_match_status"):
            self._set_text_value("iq_match_status", "Status: Chua có k?t qu?")
            self._set_text_color("iq_match_status", _COLOR_INFO)

    def _render_verdict(self, model: str, verdict: str) -> None:
        tag = f"iq_{model}_verdict"
        normalized = verdict.upper()
        if normalized == "YES":
            self._set_text_value(tag, "NEN DAT CUOC")
            self._set_text_color(tag, _COLOR_VERDICT_YES)
            return
        if normalized == "NO":
            self._set_text_value(tag, "KHONG NEN DAT CUOC")
            self._set_text_color(tag, _COLOR_VERDICT_NO)
            return
        self._set_text_value(tag, "KHONG XAC DINH")
        self._set_text_color(tag, _COLOR_VERDICT_UNKNOWN)

    def _render_result(self, result: IChingResult) -> None:
        self._set_text_value("iq_lbl_nhat_than", f"Nh?t th?n: {result.nhat_than}")
        self._set_text_value("iq_lbl_nguyet_lenh", f"Nguy?t l?nh: {result.nguyet_lenh}")
        self._set_text_value("iq_lbl_ngan", f"Ngan Cung: {(result.ngan_label or '').upper()}")
        self._set_text_value("iq_lbl_phai_cung", result.que_phai_cung_label or "")
        self._set_text_value("iq_lbl_phai_xunghop", result.que_phai_xung_label or result.que_phai_hop_label or "")
        self._set_text_value("iq_lbl_trai_cung", result.que_trai_cung_label or "")
        self._set_text_value("iq_lbl_trai_xunghop", result.que_trai_xung_label or result.que_trai_hop_label or "")

        tk_set = set(result.tk_vi_tri or [])
        tk_set_trai = set(result.tk_vi_tri_trai or [])

        # Set of moving-line positions used to highlight the VS tables
        dong_positions = {hao.hao for hao in result.que_phai if hao.is_dong}

        for hao in result.que_phai:
            i = hao.hao - 1
            the_ung = ""
            if result.the_vi_tri is not None and hao.hao == result.the_vi_tri:
                the_ung = "Th?"
            elif result.ung_vi_tri is not None and hao.hao == result.ung_vi_tri:
                the_ung = "?ng"

            # Orange background + dark text for moving lines; otherwise reset to default
            text_color = _COLOR_DONG_TEXT if hao.is_dong else _COLOR_CELL_DEFAULT
            self._set_dong_row_highlight(hao.hao, hao.is_dong)

            self._set_text_value(f"iq_p_{i}_hao", str(hao.hao))
            self._set_text_value(f"iq_p_{i}_the_ung", the_ung)
            self._set_text_value(f"iq_p_{i}_luc_than", hao.luc_than)
            self._set_text_value(f"iq_p_{i}_can_chi", hao.can_chi)
            self._set_text_value(f"iq_p_{i}_phuc_than", hao.phuc_than or "")
            for col in ("hao", "the_ung", "luc_than", "can_chi", "phuc_than"):
                self._set_text_color(f"iq_p_{i}_{col}", text_color)
            if hao.hao in tk_set:
                self._set_text_value(f"iq_p_{i}_tk", "K")
                self._set_text_color(f"iq_p_{i}_tk", _COLOR_VERDICT_NO)
            else:
                self._set_text_value(f"iq_p_{i}_tk", "")
                self._set_text_color(f"iq_p_{i}_tk", _COLOR_CELL_DEFAULT)

            self._set_text_value(f"iq_vsp_{i}_hao", hao.can_chi)
            self._set_text_value(f"iq_vsp_{i}_vs", _VS_LABEL.get(hao.vuong_suy or "", "--"))
            self._set_text_value(f"iq_vsp_{i}_ts_ngay", _TS_LABEL.get(hao.ts_ngay or "", "--"))
            self._set_text_value(f"iq_vsp_{i}_ts_thang", _TS_LABEL.get(hao.ts_thang or "", "--"))
            for col in ("hao", "vs", "ts_ngay", "ts_thang"):
                self._set_text_color(f"iq_vsp_{i}_{col}", text_color)

        for hao in result.que_trai:
            i = hao.hao - 1
            is_dong = hao.hao in dong_positions
            text_color = _COLOR_DONG_TEXT if is_dong else _COLOR_CELL_DEFAULT

            self._set_text_value(f"iq_t_{i}_luc_than", hao.luc_than)
            self._set_text_value(f"iq_t_{i}_can_chi", hao.can_chi)
            self._set_text_value(f"iq_t_{i}_luc_thu", hao.luc_thu or "--")
            self._set_text_value(f"iq_t_{i}_hao", str(hao.hao))
            for col in ("luc_than", "can_chi", "luc_thu", "hao"):
                self._set_text_color(f"iq_t_{i}_{col}", text_color)
            if hao.hao in tk_set_trai:
                self._set_text_value(f"iq_t_{i}_tk", "K")
                self._set_text_color(f"iq_t_{i}_tk", _COLOR_VERDICT_NO)
            else:
                self._set_text_value(f"iq_t_{i}_tk", "")
                self._set_text_color(f"iq_t_{i}_tk", _COLOR_CELL_DEFAULT)

            self._set_text_value(f"iq_vst_{i}_hao", hao.can_chi)
            self._set_text_value(f"iq_vst_{i}_vs", _VS_LABEL.get(hao.vuong_suy or "", "--"))
            self._set_text_value(f"iq_vst_{i}_ts_ngay", _TS_LABEL.get(hao.ts_ngay or "", "--"))
            self._set_text_value(f"iq_vst_{i}_ts_thang", _TS_LABEL.get(hao.ts_thang or "", "--"))
            for col in ("hao", "vs", "ts_ngay", "ts_thang"):
                self._set_text_color(f"iq_vst_{i}_{col}", text_color)



