"""I Ching Betting Prediction GUI — upload ảnh → Gemini OCR → RAG streaming."""

from __future__ import annotations

import asyncio
import logging
import os
import platform
import sys
import threading
from pathlib import Path
from typing import Callable

from dotenv import find_dotenv, load_dotenv


# ── Project root bootstrap (mirrors cli/main.py) ───────────────────────────────

def _find_project_root(start: Path) -> Path:
    for parent in start.resolve().parents:
        for marker in ("pyproject.toml", "setup.py", ".git"):
            if (parent / marker).exists():
                return parent
    return start.parent.parent.parent


if __name__ == "__main__":
    _root = _find_project_root(Path(__file__).resolve())
    if str(_root) not in sys.path:
        sys.path.insert(0, str(_root))

load_dotenv(find_dotenv(usecwd=True))

import dearpygui.dearpygui as dpg  # noqa: E402

from src.iching._config import FONT_PATHS, KNOWLEDGE_DIR  # noqa: E402

BETTING_KNOWLEDGE_DIR = KNOWLEDGE_DIR / "predict" / "betting"

from src.iching.core.data_models import IChingResult  # noqa: E402
from src.iching.core.result_extractor import IChingResultExtractor  # noqa: E402
from src.iching.rag.chain import ChainResult, RAGChain, StepResult  # noqa: E402
from src.iching.rag.knowledge_loader import KnowledgeLoader, ReasoningStep  # noqa: E402

_log = logging.getLogger(__name__)


# ── Betting modes: step_id sets per loại cược ─────────────────────────────────
# None = chạy tất cả steps không lọc

_BETTING_MODES: dict[str, set[str] | None] = {
    "Tất cả":          None,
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


# ── Unicode font loader ────────────────────────────────────────────────────────

_large_font: int | None = None


def _load_fonts() -> None:
    """Load font Unicode hỗ trợ tiếng Việt (16px toàn app + 36px cho verdict)."""
    global _large_font
    os_name = platform.system()
    candidate_paths = FONT_PATHS.get(os_name, [])

    font_path: str | None = None
    for fp in candidate_paths:
        if Path(fp).exists():
            font_path = fp
            break

    if font_path is None:
        _log.warning(
            "Không tìm thấy font Unicode. Tiếng Việt có thể hiển thị sai. "
            "Thử cài Arial Unicode hoặc Microsoft YaHei."
        )
        return

    _log.info("Dùng font: %s", font_path)
    with dpg.font_registry():
        with dpg.font(font_path, 16) as default_font:
            dpg.add_font_range_hint(dpg.mvFontRangeHint_Default)
            dpg.add_font_range_hint(dpg.mvFontRangeHint_Vietnamese)
        with dpg.font(font_path, 36) as large_font:
            dpg.add_font_range_hint(dpg.mvFontRangeHint_Default)
            dpg.add_font_range_hint(dpg.mvFontRangeHint_Vietnamese)

    dpg.bind_font(default_font)
    _large_font = large_font


# ── Streaming RAGChain subclass ────────────────────────────────────────────────

class _StreamingRAGChain(RAGChain):
    """RAGChain với per-step callback + optional step filter theo betting mode."""

    def __init__(
        self,
        *,
        on_step_done: Callable[[int, StepResult], None],
        on_chain_done: Callable[[ChainResult], None],
        allowed_step_ids: set[str] | None = None,
        **kwargs: object,
    ) -> None:
        super().__init__(**kwargs)  # type: ignore[arg-type]
        self._on_step_done = on_step_done
        self._on_chain_done = on_chain_done
        self._allowed_step_ids = allowed_step_ids

    async def run(self, iching_result: IChingResult) -> ChainResult:
        all_steps = self.loader.load_steps()

        # Lọc theo mode — giữ thứ tự gốc
        steps_meta = (
            all_steps
            if self._allowed_step_ids is None
            else [s for s in all_steps if s.step_id in self._allowed_step_ids]
        )

        accumulated_context = ""
        results: list[StepResult] = []

        for idx, step in enumerate(steps_meta):
            docs = self.loader.load_topic(step.file)
            prompt = self._build_prompt(iching_result, docs, step, accumulated_context)
            response = await self.gemini.complete(prompt)
            step_result = StepResult(step.step_id, step.topic, response)
            results.append(step_result)
            accumulated_context += f"\n### {step.topic}\n{response}\n"
            self._on_step_done(idx, step_result)

        final = await self._synthesize(iching_result, accumulated_context)
        chain_result = ChainResult(
            steps=results,
            final_interpretation=final,
            hexagram_context=iching_result.to_dict(),
        )
        self._on_chain_done(chain_result)
        return chain_result


# ── GUI state ──────────────────────────────────────────────────────────────────

_image_path: str = ""
_selected_mode: str = "Tất cả"
_all_steps: list[ReasoningStep] = []   # loaded once at startup

TAG_STATUS       = "status_text"
TAG_RUN_BTN      = "run_button"
TAG_FILE_LABEL   = "file_label"
TAG_MODE_COMBO   = "mode_combo"
TAG_SYNTHESIS_SEP   = "synthesis_sep"
TAG_SYNTHESIS_LABEL = "synthesis_label"
TAG_SYNTHESIS_TEXT  = "synthesis_text"
TAG_VERDICT_SEP   = "verdict_sep"
TAG_VERDICT_LABEL = "verdict_label"
TAG_VERDICT_TEXT  = "verdict_text"
TAG_VERDICT_SUB   = "verdict_sub"


def _step_group_tag(step_id: str) -> str:
    return f"step_group_{step_id}"


def _step_text_tag(step_id: str) -> str:
    return f"step_text_{step_id}"


# ── Pipeline ───────────────────────────────────────────────────────────────────

async def _run_pipeline(image_path: str, mode: str) -> None:
    api_key = os.environ.get("GEMINI_TEXT_API_KEY", "")
    allowed_ids = _BETTING_MODES.get(mode)  # None = tất cả

    # Tính số bước sẽ chạy để hiển thị tiến độ
    if allowed_ids is None:
        active_steps = _all_steps
    else:
        active_steps = [s for s in _all_steps if s.step_id in allowed_ids]
    total = len(active_steps)

    # OCR
    dpg.set_value(TAG_STATUS, "Trạng thái: Đang OCR ảnh bằng Gemini...")
    try:
        extractor = IChingResultExtractor(api_key=api_key)
        iching_result = extractor.extract_from_image(image_path)
    except Exception as exc:
        dpg.set_value(TAG_STATUS, f"Lỗi OCR: {exc}")
        dpg.configure_item(TAG_RUN_BTN, enabled=True)
        return

    if iching_result is None:
        dpg.set_value(TAG_STATUS, "Lỗi: Không đọc được quẻ từ ảnh. Hãy thử ảnh rõ hơn.")
        dpg.configure_item(TAG_RUN_BTN, enabled=True)
        return

    dpg.set_value(TAG_STATUS, f"OCR xong. Chạy RAG [{mode}] — {total} bước...")

    def on_step_done(idx: int, step: StepResult) -> None:
        dpg.configure_item(_step_group_tag(step.step_id), show=True)
        dpg.configure_item(_step_text_tag(step.step_id), default_value=step.reasoning)
        dpg.set_value(
            TAG_STATUS,
            f"Trạng thái: [{mode}] Bước {idx + 1}/{total} — {step.topic}",
        )

    def on_chain_done(chain_result: ChainResult) -> None:
        dpg.configure_item(TAG_SYNTHESIS_SEP, show=True)
        dpg.configure_item(TAG_SYNTHESIS_LABEL, show=True)
        dpg.configure_item(
            TAG_SYNTHESIS_TEXT,
            default_value=chain_result.final_interpretation,
            show=True,
        )
        dpg.set_value(TAG_STATUS, "Trạng thái: Đang rút ra kết luận YES/NO...")

    try:
        chain = _StreamingRAGChain(
            knowledge_dir=BETTING_KNOWLEDGE_DIR,
            gemini_api_key=api_key,
            base_knowledge_dir=KNOWLEDGE_DIR,
            allowed_step_ids=allowed_ids,
            on_step_done=on_step_done,
            on_chain_done=on_chain_done,
        )
        chain_result = await chain.run(iching_result)
    except Exception as exc:
        err_str = str(exc)
        if "10060" in err_str or "timed out" in err_str.lower() or "WinError" in err_str:
            msg = (
                "Lỗi mạng: Không kết nối được Gemini API. "
                "Kiểm tra VPN / firewall, hoặc set GEMINI_TEXT_MODEL=gemini-2.0-flash trong .env"
            )
        else:
            msg = f"Lỗi RAG: {exc}"
        dpg.set_value(TAG_STATUS, msg)
        dpg.configure_item(TAG_RUN_BTN, enabled=True)
        return

    # Verdict YES/NO
    try:
        verdict_prompt = (
            f"Dựa trên phân tích quẻ I Ching (loại cược: {mode}) dưới đây, "
            "hãy đưa ra kết luận CUỐI CÙNG cho quyết định đặt cược:\n\n"
            f"{chain_result.final_interpretation}\n\n"
            "Chỉ trả lời đúng 1 từ: YES (nên đặt cược) hoặc NO (không nên đặt cược).\n"
            "Không giải thích thêm bất cứ điều gì."
        )
        raw_verdict = await chain.gemini.complete(verdict_prompt)
        verdict = "YES" if "YES" in raw_verdict.upper() else "NO"
    except Exception:
        verdict = "?"

    _show_verdict(verdict)
    dpg.set_value(TAG_STATUS, f"Trạng thái: Hoàn thành! [{mode}]")
    dpg.configure_item(TAG_RUN_BTN, enabled=True)


def _show_verdict(verdict: str) -> None:
    if verdict == "YES":
        color = (60, 220, 100)
        label_text = "NÊN ĐẶT CƯỢC"
    elif verdict == "NO":
        color = (255, 80, 80)
        label_text = "KHÔNG NÊN ĐẶT CƯỢC"
    else:
        color = (255, 215, 0)
        label_text = "KHÔNG XÁC ĐỊNH"

    dpg.configure_item(TAG_VERDICT_SEP, show=True)
    dpg.configure_item(TAG_VERDICT_LABEL, show=True)
    dpg.configure_item(TAG_VERDICT_TEXT, default_value=verdict, color=color, show=True)
    dpg.configure_item(TAG_VERDICT_SUB, default_value=label_text, color=color, show=True)


def _pipeline_thread(image_path: str, mode: str) -> None:
    asyncio.run(_run_pipeline(image_path, mode))


# ── Callbacks ──────────────────────────────────────────────────────────────────

def _on_file_selected(sender: object, app_data: dict) -> None:
    global _image_path
    path = app_data.get("file_path_name", "")
    if path:
        _image_path = path
        dpg.configure_item(TAG_FILE_LABEL, default_value=Path(path).name)
        dpg.configure_item(TAG_RUN_BTN, enabled=True)


def _on_mode_changed(sender: object, app_data: str) -> None:
    global _selected_mode
    _selected_mode = app_data


def _on_run_clicked() -> None:
    if not _image_path:
        dpg.set_value(TAG_STATUS, "Lỗi: Chưa chọn file ảnh.")
        return
    if not Path(_image_path).exists():
        dpg.set_value(TAG_STATUS, "Lỗi: File không tồn tại.")
        return

    # Reset tất cả step groups
    for step in _all_steps:
        dpg.configure_item(_step_group_tag(step.step_id), show=False)
        dpg.configure_item(_step_text_tag(step.step_id), default_value="")

    dpg.configure_item(TAG_SYNTHESIS_SEP, show=False)
    dpg.configure_item(TAG_SYNTHESIS_LABEL, show=False)
    dpg.configure_item(TAG_SYNTHESIS_TEXT, default_value="", show=False)
    dpg.configure_item(TAG_VERDICT_SEP, show=False)
    dpg.configure_item(TAG_VERDICT_LABEL, show=False)
    dpg.configure_item(TAG_VERDICT_TEXT, default_value="", show=False)
    dpg.configure_item(TAG_VERDICT_SUB, default_value="", show=False)

    dpg.configure_item(TAG_RUN_BTN, enabled=False)
    dpg.set_value(TAG_STATUS, "Trạng thái: Đang khởi động...")

    mode = _selected_mode
    threading.Thread(
        target=_pipeline_thread,
        args=(_image_path, mode),
        daemon=True,
    ).start()


# ── UI Builder ─────────────────────────────────────────────────────────────────

def _build_ui() -> None:
    global _all_steps

    try:
        loader = KnowledgeLoader(BETTING_KNOWLEDGE_DIR)
        _all_steps = loader.load_steps()
    except Exception:
        _all_steps = []

    mode_items = list(_BETTING_MODES.keys())

    with dpg.window(label="I Ching Betting Prediction", tag="main_window", no_close=True):

        # ── Toolbar ───────────────────────────────────────────────────────────
        with dpg.group(horizontal=True):
            dpg.add_button(
                label="Chọn ảnh",
                callback=lambda: dpg.show_item("file_dialog"),
                width=100,
            )
            dpg.add_text("Chưa chọn file", tag=TAG_FILE_LABEL)
            dpg.add_spacer(width=16)
            dpg.add_text("Loại cược:")
            dpg.add_combo(
                tag=TAG_MODE_COMBO,
                items=mode_items,
                default_value=mode_items[0],
                callback=_on_mode_changed,
                width=200,
            )
            dpg.add_spacer(width=12)
            dpg.add_button(
                label="▶  Dự đoán",
                tag=TAG_RUN_BTN,
                callback=_on_run_clicked,
                enabled=False,
                width=120,
            )

        dpg.add_separator()
        dpg.add_text("Trạng thái: Đang chờ...", tag=TAG_STATUS)
        dpg.add_separator()

        # ── Scrollable results — tạo group cho TẤT CẢ steps ─────────────────
        with dpg.child_window(autosize_x=True, height=560, border=False):
            for step in _all_steps:
                with dpg.group(tag=_step_group_tag(step.step_id), show=False):
                    dpg.add_text(
                        f"▌ Bước {step.step_id} — {step.topic}",
                        color=(255, 215, 0),
                    )
                    dpg.add_text("", tag=_step_text_tag(step.step_id), wrap=860)
                    dpg.add_spacer(height=10)

            dpg.add_separator(tag=TAG_SYNTHESIS_SEP, show=False)
            dpg.add_spacer(height=4)
            dpg.add_text(
                "══ TỔNG HỢP ══",
                tag=TAG_SYNTHESIS_LABEL,
                show=False,
                color=(100, 220, 255),
            )
            dpg.add_text("", tag=TAG_SYNTHESIS_TEXT, wrap=860, show=False)

            dpg.add_spacer(height=12)
            dpg.add_separator(tag=TAG_VERDICT_SEP, show=False)
            dpg.add_spacer(height=8)
            dpg.add_text(
                "══ KẾT LUẬN ══",
                tag=TAG_VERDICT_LABEL,
                show=False,
                color=(255, 255, 255),
            )
            dpg.add_spacer(height=6)
            dpg.add_text("", tag=TAG_VERDICT_TEXT, show=False)
            dpg.add_text("", tag=TAG_VERDICT_SUB, show=False)
            dpg.add_spacer(height=12)

    if _large_font is not None:
        dpg.bind_item_font(TAG_VERDICT_TEXT, _large_font)

    with dpg.file_dialog(
        tag="file_dialog",
        directory_selector=False,
        show=False,
        callback=_on_file_selected,
        width=700,
        height=400,
    ):
        dpg.add_file_extension(".png", color=(0, 255, 0, 255))
        dpg.add_file_extension(".jpg", color=(0, 255, 0, 255))
        dpg.add_file_extension(".jpeg", color=(0, 255, 0, 255))


# ── Entry point ────────────────────────────────────────────────────────────────

def main() -> None:
    logging.basicConfig(level=logging.INFO)

    if not os.environ.get("GEMINI_TEXT_API_KEY"):
        _log.warning("GEMINI_TEXT_API_KEY chưa được set. Hãy kiểm tra file .env")

    dpg.create_context()
    _load_fonts()
    _build_ui()
    dpg.create_viewport(title="I Ching Betting Prediction", width=980, height=740)
    dpg.setup_dearpygui()
    dpg.set_primary_window("main_window", True)
    dpg.show_viewport()
    dpg.start_dearpygui()
    dpg.destroy_context()


if __name__ == "__main__":
    main()
