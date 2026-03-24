from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from src.enrichment.gemini_text_client import GeminiTextClient
from src.iching.core.data_models import IChingResult
from src.iching.rag.knowledge_loader import KnowledgeLoader, ReasoningStep

# Files chứa kiến thức nền về độ mạnh/yếu của hào (Spine + L2 + L3 modifiers)
_STRENGTH_FILES = ["01a-spine.md", "01b-l2-modifiers.md", "01c-l3-modifiers.md"]

@dataclass
class StepResult:
    step_id: str
    topic: str
    reasoning: str


@dataclass
class ChainResult:
    steps: list[StepResult]
    final_interpretation: str
    hexagram_context: dict[str, Any]


class RAGChain:
    def __init__(
        self,
        knowledge_dir: Path,
        gemini_api_key: str,
        base_knowledge_dir: Path | None = None,
    ) -> None:
        self.loader = KnowledgeLoader(knowledge_dir)

        # Nếu có base_knowledge_dir (vd: luc-hao/) thì load reference + strength từ đó.
        # Ngược lại fallback về knowledge_dir (giữ tương thích với CLI hiện tại).
        _base = KnowledgeLoader(base_knowledge_dir) if base_knowledge_dir else self.loader
        self._reference = _base.load_reference()
        self._strength_knowledge = _base.load_named_files(_STRENGTH_FILES)

        # Đọc model từ env var GEMINI_TEXT_MODEL để bỏ qua auto-discovery nếu cần.
        # Nếu không set, dùng "auto" → GeminiTextClient tự discover nhưng có fallback.
        _model = os.environ.get("GEMINI_TEXT_MODEL", "auto")
        self.gemini = GeminiTextClient(api_key=gemini_api_key, model=_model)

    async def run(self, iching_result: IChingResult) -> ChainResult:
        steps_meta = self.loader.load_steps()
        accumulated_context = ""
        results: list[StepResult] = []

        for step in steps_meta:
            docs = self.loader.load_topic(step.file)
            prompt = self._build_prompt(iching_result, docs, step, accumulated_context)
            response = await self.gemini.complete(prompt)
            results.append(StepResult(step.step_id, step.topic, response))
            accumulated_context += f"\n### {step.topic}\n{response}\n"

        final = await self._synthesize(iching_result, accumulated_context)
        return ChainResult(
            steps=results,
            final_interpretation=final,
            hexagram_context=iching_result.to_dict(),
        )

    def _build_prompt(
        self,
        hexagram: IChingResult,
        topic_docs: str,
        step: ReasoningStep,
        prior_context: str,
    ) -> str:
        hao_dong = [h for h in hexagram.que_phai if h.is_dong]
        hao_dong_str = ", ".join(f"Hào {h.hao}" for h in hao_dong) or "Không có hào động"

        prior_section = prior_context.strip() or "(Chưa có — đây là bước đầu tiên)"

        reference_section = (
            f"=== KIẾN THỨC NỀN (THAM KHẢO) ===\n{self._reference}\n\n"
            if self._reference
            else ""
        )
        strength_section = (
            f"=== ĐỘ MẠNH/YẾU HÀO (SPINE + MODIFIERS) ===\n{self._strength_knowledge}\n\n"
            if self._strength_knowledge
            else ""
        )

        return f"""\
Bạn đang luận đoán quẻ theo từng khía cạnh.

{reference_section}{strength_section}=== THÔNG TIN QUẺ ===
Nhật thần: {hexagram.nhat_than}
Nguyệt lệnh: {hexagram.nguyet_lenh}
Hào động: {hao_dong_str}
Thế hào: Hào {hexagram.the_vi_tri}
Ứng hào: Hào {hexagram.ung_vi_tri}

=== KIẾN THỨC ({step.topic}) ===
{topic_docs}

=== LUẬN ĐOÁN ĐÃ CÓ ===
{prior_section}

=== NHIỆM VỤ ===
Luận đoán {step.topic} của quẻ này dựa trên kiến thức trên.
Kết hợp với luận đoán đã có để tạo góc nhìn nhất quán.
Trả lời bằng tiếng Việt, súc tích và chính xác.
"""

    async def _synthesize(self, hexagram: IChingResult, accumulated_context: str) -> str:
        prompt = f"""\
Dưới đây là toàn bộ luận đoán theo từng khía cạnh của quẻ:

{accumulated_context}

=== NHIỆM VỤ ===
Tổng hợp tất cả các luận đoán trên thành một đoạn văn hoàn chỉnh, mạch lạc.
Trả lời bằng tiếng Việt.
"""
        return await self.gemini.complete(prompt)
