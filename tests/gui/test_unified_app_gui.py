from __future__ import annotations

import importlib.util
import sys
import types
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from uuid import uuid4


class FakeDPG:
    def __init__(self) -> None:
        self.values: dict[str, object] = {}
        self.configured: dict[str, dict[str, object]] = {}
        self.shown: list[str] = []
        self.hidden: list[str] = []

    def set_value(self, tag: str, value: object) -> None:
        self.values[tag] = value

    def get_value(self, tag: str) -> object:
        return self.values.get(tag, "")

    def configure_item(self, tag: str, **kwargs: object) -> None:
        self.configured.setdefault(tag, {}).update(kwargs)

    def show_item(self, tag: str) -> None:
        self.shown.append(tag)

    def hide_item(self, tag: str) -> None:
        self.hidden.append(tag)

    def does_item_exist(self, tag: str) -> bool:
        return True


def _install_stubs() -> None:
    src_mod = sys.modules.get("src")
    if src_mod is None:
        src_mod = types.ModuleType("src")
        setattr(src_mod, "__path__", [])
        sys.modules["src"] = src_mod
    iching_mod = types.ModuleType("src.iching")
    core_mod = types.ModuleType("src.iching.core")
    rag_mod = types.ModuleType("src.iching.rag")
    setattr(iching_mod, "__path__", [])
    setattr(core_mod, "__path__", [])
    setattr(rag_mod, "__path__", [])

    config_mod = types.ModuleType("src.iching._config")
    setattr(config_mod, "KNOWLEDGE_DIR", Path("."))

    data_models_mod = types.ModuleType("src.iching.core.data_models")

    class IChingResult:  # pragma: no cover
        pass

    setattr(data_models_mod, "IChingResult", IChingResult)

    result_extractor_mod = types.ModuleType("src.iching.core.result_extractor")

    class IChingResultExtractor:  # pragma: no cover
        def __init__(self, api_key: str = "") -> None:
            self.api_key = api_key

        def extract_from_image(self, image_path: str):
            return None

    setattr(result_extractor_mod, "IChingResultExtractor", IChingResultExtractor)

    tables_mod = types.ModuleType("src.iching.core.tables")
    can_order = tuple(["Giáp", "Ất", "Bính", "Đinh", "Mậu", "Kỷ", "Canh", "Tân", "Nhâm", "Quý"])
    chi_order = tuple(["Tý", "Sửu", "Dần", "Mão", "Thìn", "Tỵ", "Ngọ", "Mùi", "Thân", "Dậu", "Tuất", "Hợi"])
    setattr(tables_mod, "CAN_ORDER", can_order)
    setattr(tables_mod, "CHI_ORDER", chi_order)
    setattr(tables_mod, "CAN_DISPLAY", {item: item for item in can_order})
    setattr(tables_mod, "CHI_DISPLAY", {item: item for item in chi_order})

    chain_mod = types.ModuleType("src.iching.rag.chain")

    class StepResult:
        def __init__(self, step_id: str, topic: str, reasoning: str) -> None:
            self.step_id = step_id
            self.topic = topic
            self.reasoning = reasoning

    class ChainResult:
        def __init__(self, steps=None, final_interpretation: str = "", hexagram_context=None) -> None:
            self.steps = steps or []
            self.final_interpretation = final_interpretation
            self.hexagram_context = hexagram_context or {}

    class _FakeLoader:
        def load_steps(self):
            return []

    class _FakeGemini:
        async def complete(self, prompt: str) -> str:
            return "YES"

    class RAGChain:
        def __init__(self, **kwargs) -> None:
            self.loader = _FakeLoader()
            self.gemini = _FakeGemini()

        def _build_step_prompt(self, step, iching_result, accumulated_context: str) -> str:
            return ""

        async def _synthesize(self, iching_result, accumulated_context: str) -> str:
            return ""

    setattr(chain_mod, "StepResult", StepResult)
    setattr(chain_mod, "ChainResult", ChainResult)
    setattr(chain_mod, "RAGChain", RAGChain)

    knowledge_mod = types.ModuleType("src.iching.rag.knowledge_loader")

    class ReasoningStep:
        def __init__(self, step_id: str = "", topic: str = "") -> None:
            self.step_id = step_id
            self.topic = topic

    class KnowledgeLoader:
        def __init__(self, path: Path) -> None:
            self.path = path

        def load_steps(self):
            return []

    setattr(knowledge_mod, "ReasoningStep", ReasoningStep)
    setattr(knowledge_mod, "KnowledgeLoader", KnowledgeLoader)

    sys.modules["src.iching"] = iching_mod
    sys.modules["src.iching.core"] = core_mod
    sys.modules["src.iching.rag"] = rag_mod
    sys.modules["src.iching._config"] = config_mod
    sys.modules["src.iching.core.data_models"] = data_models_mod
    sys.modules["src.iching.core.result_extractor"] = result_extractor_mod
    sys.modules["src.iching.core.tables"] = tables_mod
    sys.modules["src.iching.rag.chain"] = chain_mod
    sys.modules["src.iching.rag.knowledge_loader"] = knowledge_mod
    setattr(src_mod, "iching", iching_mod)
    setattr(iching_mod, "core", core_mod)
    setattr(iching_mod, "rag", rag_mod)


def _load_script_module() -> Any:
    patched_module_names = [
        "src.iching",
        "src.iching.core",
        "src.iching.rag",
        "src.iching._config",
        "src.iching.core.data_models",
        "src.iching.core.result_extractor",
        "src.iching.core.tables",
        "src.iching.rag.chain",
        "src.iching.rag.knowledge_loader",
    ]
    original_modules = {name: sys.modules.get(name) for name in patched_module_names}
    _install_stubs()
    script_path = Path(__file__).resolve().parents[2] / "scripts" / "test_an_que.py"
    name = f"unified_iching_{uuid4().hex}"
    spec = importlib.util.spec_from_file_location(name, script_path)
    assert spec is not None and spec.loader is not None
    module: Any = importlib.util.module_from_spec(spec)
    try:
        spec.loader.exec_module(module)
    finally:
        for module_name, original in original_modules.items():
            if original is None:
                sys.modules.pop(module_name, None)
                continue
            sys.modules[module_name] = original
    return module


def _make_result(moving: set[int] | None = None):
    moving = moving or set()
    que_phai = [SimpleNamespace(hao=i, is_dong=(i in moving)) for i in range(1, 7)]
    return SimpleNamespace(
        nhat_than="Sửu-Thổ",
        nguyet_lenh="Tý-Thủy",
        the_vi_tri=2,
        ung_vi_tri=5,
        que_phai=que_phai,
    )


def test_on_send_to_predict_moves_last_result(monkeypatch) -> None:
    module = _load_script_module()
    fake_dpg = FakeDPG()
    monkeypatch.setattr(module, "dpg", fake_dpg)

    fake_result = object()
    module._last_result = fake_result

    calls: dict[str, object] = {"refresh": False, "source": None}
    monkeypatch.setattr(module, "_refresh_predict_summary", lambda: calls.__setitem__("refresh", True))
    monkeypatch.setattr(module, "_apply_predict_source", lambda source: calls.__setitem__("source", source))

    module._on_send_to_predict()

    assert module._shared_result is fake_result
    assert fake_dpg.values["predict_source_radio"] == "Từ An Quẻ"
    assert fake_dpg.values["main_tabs"] == "tab_du_doan"
    assert calls == {"refresh": True, "source": "Từ An Quẻ"}


def test_refresh_predict_summary_without_result(monkeypatch) -> None:
    module = _load_script_module()
    fake_dpg = FakeDPG()
    monkeypatch.setattr(module, "dpg", fake_dpg)

    module._shared_result = None
    module._refresh_predict_summary()

    assert "Chưa có quẻ" in str(fake_dpg.values["lbl_predict_badge"])
    assert fake_dpg.values["lbl_predict_summary_nhat"] == ""
    assert fake_dpg.values["lbl_predict_summary_the_ung"] == ""
    assert fake_dpg.values["lbl_predict_summary_dong"] == ""


def test_refresh_predict_summary_with_result(monkeypatch) -> None:
    module = _load_script_module()
    fake_dpg = FakeDPG()
    monkeypatch.setattr(module, "dpg", fake_dpg)

    module._shared_result = _make_result({2, 5})
    module._refresh_predict_summary()

    assert fake_dpg.values["lbl_predict_badge"] == "✓ Đã nhận quẻ từ An Quẻ"
    assert fake_dpg.values["lbl_predict_summary_nhat"] == "Nhật Thần: Sửu-Thổ   Nguyệt Lệnh: Tý-Thủy"
    assert fake_dpg.values["lbl_predict_summary_the_ung"] == "Thế: Hào 2   Ứng: Hào 5"
    assert fake_dpg.values["lbl_predict_summary_dong"] == "Hào động: 2, 5"


def test_apply_predict_source_toggles_visibility_and_enable(monkeypatch) -> None:
    module = _load_script_module()
    fake_dpg = FakeDPG()
    monkeypatch.setattr(module, "dpg", fake_dpg)

    module._shared_result = None
    module._apply_predict_source("Từ An Quẻ")
    assert "grp_predict_summary" in fake_dpg.shown
    assert "grp_predict_file" in fake_dpg.hidden
    assert fake_dpg.configured["predict_run_btn"]["enabled"] is False

    module._shared_result = object()
    module._apply_predict_source("Từ An Quẻ")
    assert fake_dpg.configured["predict_run_btn"]["enabled"] is True

    module._predict_image_path = ""
    module._apply_predict_source("Upload ảnh")
    assert fake_dpg.configured["predict_run_btn"]["enabled"] is False

    module._predict_image_path = "C:/tmp/a.png"
    module._apply_predict_source("Upload ảnh")
    assert fake_dpg.configured["predict_run_btn"]["enabled"] is True


def test_on_predict_file_selected_updates_path_and_label(monkeypatch) -> None:
    module = _load_script_module()
    fake_dpg = FakeDPG()
    monkeypatch.setattr(module, "dpg", fake_dpg)

    module._on_predict_file_selected(None, {"file_path_name": "C:/tmp/hexagram.png"})

    assert module._predict_image_path == "C:/tmp/hexagram.png"
    assert fake_dpg.values["predict_file_label"] == "hexagram.png"
    assert fake_dpg.configured["predict_run_btn"]["enabled"] is True


def test_on_predict_run_clicked_requires_shared_result(monkeypatch) -> None:
    module = _load_script_module()
    fake_dpg = FakeDPG()
    monkeypatch.setattr(module, "dpg", fake_dpg)
    monkeypatch.setattr(module, "_reset_predict_output", lambda: None)

    fake_dpg.values["predict_source_radio"] = "Từ An Quẻ"
    fake_dpg.values["predict_mode_combo"] = "Tất cả"
    module._shared_result = None

    module._on_predict_run_clicked()

    assert fake_dpg.values["predict_status"] == "Lỗi: Chưa có quẻ từ An Quẻ."
    assert fake_dpg.configured["predict_run_btn"]["enabled"] is True


def test_on_predict_run_clicked_requires_existing_upload_file(monkeypatch) -> None:
    module = _load_script_module()
    fake_dpg = FakeDPG()
    monkeypatch.setattr(module, "dpg", fake_dpg)
    monkeypatch.setattr(module, "_reset_predict_output", lambda: None)

    fake_dpg.values["predict_source_radio"] = "Upload ảnh"
    fake_dpg.values["predict_mode_combo"] = "Tất cả"
    module._predict_image_path = ""

    module._on_predict_run_clicked()

    assert fake_dpg.values["predict_status"] == "Lỗi: Chưa chọn file hoặc file không tồn tại."
    assert fake_dpg.configured["predict_run_btn"]["enabled"] is True


def test_reset_predict_output_clears_tags(monkeypatch) -> None:
    module = _load_script_module()
    fake_dpg = FakeDPG()
    monkeypatch.setattr(module, "dpg", fake_dpg)

    module._all_steps = [SimpleNamespace(step_id="a"), SimpleNamespace(step_id="b")]
    module._reset_predict_output()

    assert fake_dpg.configured["pd_step_group_a"]["show"] is False
    assert fake_dpg.configured["pd_step_group_b"]["show"] is False
    assert fake_dpg.values["pd_synthesis_text"] == ""
    assert fake_dpg.values["pd_verdict_text"] == ""
    assert fake_dpg.values["pd_verdict_sub"] == ""


def test_show_predict_verdict_yes(monkeypatch) -> None:
    module = _load_script_module()
    fake_dpg = FakeDPG()
    monkeypatch.setattr(module, "dpg", fake_dpg)

    module._show_predict_verdict("YES")

    assert fake_dpg.configured["pd_verdict_text"]["default_value"] == "YES"
    assert fake_dpg.configured["pd_verdict_sub"]["default_value"] == "NÊN ĐẶT CƯỢC"
