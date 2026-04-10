from __future__ import annotations

import json
import os
import re
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol, runtime_checkable

from src.iching.core.data_models import HaoInfo, IChingResult
from src.iching.core.luc_hao_signals import build_structured_luc_hao_signals
from src.iching.core.tables import CHI_DISPLAY, CHI_ORDER
from src.iching.rag.knowledge_loader import KnowledgeLoader, ReasoningStep

# Files that define line-strength baseline + modifiers.
_STRENGTH_FILES = ["01a-spine.md", "01b-l2-modifiers.md", "01c-l3-modifiers.md"]
_SNAKE_CHI = CHI_ORDER[5]
_WORD_PATTERN = re.compile(r"[A-Za-zÀ-ỹà-ỹ]+")


def _ascii_fold(value: str) -> str:
    normalized = unicodedata.normalize("NFKD", value)
    return "".join(ch for ch in normalized if not unicodedata.combining(ch)).lower()


_CHI_TOKEN_MAP: dict[str, str] = {}
for _chi in CHI_ORDER:
    _CHI_TOKEN_MAP[_chi.lower()] = _chi
    _CHI_TOKEN_MAP[_ascii_fold(_chi)] = _chi

for _chi_key, _display in CHI_DISPLAY.items():
    _CHI_TOKEN_MAP[_display.lower()] = _chi_key
    _CHI_TOKEN_MAP[_ascii_fold(_display)] = _chi_key

_CHI_TOKEN_MAP.update(
    {
        "ti": _SNAKE_CHI,
        "ti.": _SNAKE_CHI,
        _ascii_fold("tị"): _SNAKE_CHI,
        _ascii_fold("tỵ"): _SNAKE_CHI,
    }
)


def _tokenize(value: str) -> list[str]:
    lowered = value.lower().strip()
    tokens: list[str] = [lowered]
    tokens.extend(_WORD_PATTERN.findall(lowered))
    tokens.extend(part for part in re.split(r"[\s\-_/:]+", lowered) if part)

    seen: set[str] = set()
    uniq_tokens: list[str] = []
    for token in tokens:
        clean = token.strip(".,;:()[]{}\"' ")
        if not clean or clean in seen:
            continue
        seen.add(clean)
        uniq_tokens.append(clean)
    return uniq_tokens


def _extract_chi_from_text(value: str | None) -> str | None:
    if not value:
        return None
    for token in _tokenize(value):
        for key in (token, _ascii_fold(token)):
            if key in _CHI_TOKEN_MAP:
                return _CHI_TOKEN_MAP[key]
    return None


def _extract_chi_from_can_chi(value: str | None) -> str | None:
    if not value:
        return None
    first_part = value.split("-", maxsplit=1)[0].strip()
    return _extract_chi_from_text(first_part) or _extract_chi_from_text(value)


def _ordered_haos(lines: list[HaoInfo]) -> list[HaoInfo] | None:
    if len(lines) != 6:
        return None
    ordered = sorted(lines, key=lambda item: item.hao)
    if [item.hao for item in ordered] != [1, 2, 3, 4, 5, 6]:
        return None
    return ordered


def _extract_di_chi(lines: list[HaoInfo]) -> list[str] | None:
    ordered = _ordered_haos(lines)
    if ordered is None:
        return None

    result: list[str] = []
    for line in ordered:
        chi = _extract_chi_from_can_chi(line.can_chi)
        if chi is None:
            return None
        result.append(chi)
    return result


def _extract_moving(lines: list[HaoInfo]) -> list[bool] | None:
    ordered = _ordered_haos(lines)
    if ordered is None:
        return None
    return [line.is_dong for line in ordered]


@runtime_checkable
class LLMClient(Protocol):
    async def complete(self, prompt: str) -> str: ...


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
        *,
        llm_client: LLMClient | None = None,
        gemini_api_key: str | None = None,
        base_knowledge_dir: Path | None = None,
    ) -> None:
        self.loader = KnowledgeLoader(knowledge_dir)

        base_loader = KnowledgeLoader(base_knowledge_dir) if base_knowledge_dir else self.loader
        self._reference = base_loader.load_reference()
        self._strength_knowledge = base_loader.load_named_files(_STRENGTH_FILES)

        if llm_client is not None:
            self.gemini = llm_client
        elif gemini_api_key:
            from src.enrichment.gemini_text_client import GeminiTextClient

            model = os.environ.get("GEMINI_TEXT_MODEL", "auto")
            self.gemini = GeminiTextClient(api_key=gemini_api_key, model=model)
        else:
            raise ValueError("Either llm_client or gemini_api_key is required for RAGChain.")

    async def complete(self, prompt: str) -> str:
        return await self._call_llm(prompt)

    async def _call_llm(self, prompt: str) -> str:
        return await self.gemini.complete(prompt)

    def _ensure_structured_signals(self, iching_result: IChingResult) -> IChingResult:
        if iching_result.structured_signals:
            return iching_result

        di_chi_6 = _extract_di_chi(iching_result.que_phai)
        bien_di_chi_6 = _extract_di_chi(iching_result.que_trai)
        moving = _extract_moving(iching_result.que_phai)
        if di_chi_6 is None or bien_di_chi_6 is None or moving is None:
            return iching_result

        nhat_chi = _extract_chi_from_can_chi(iching_result.nhat_than)
        nguyet_chi = _extract_chi_from_can_chi(iching_result.nguyet_lenh)

        try:
            structured_signals = build_structured_luc_hao_signals(
                di_chi_6=di_chi_6,
                bien_di_chi_6=bien_di_chi_6,
                moving=moving,
                nhat_chi=nhat_chi,
                nguyet_chi=nguyet_chi,
                ngan_label=iching_result.ngan_label,
            )
        except (TypeError, ValueError):
            return iching_result

        payload = iching_result.to_dict()
        payload["structured_signals"] = structured_signals
        return IChingResult.from_dict(payload)

    @staticmethod
    def _structured_prompt_block(hexagram: IChingResult) -> str:
        if not hexagram.structured_signals:
            return ""
        blob = json.dumps(hexagram.structured_signals, ensure_ascii=False, indent=2)
        return f"=== TIN HIEU CAU TRUC (JSON) ===\n{blob}\n\n"

    async def run(self, iching_result: IChingResult) -> ChainResult:
        working_hexagram = self._ensure_structured_signals(iching_result)
        steps_meta = self.loader.load_steps()
        accumulated_context = ""
        results: list[StepResult] = []

        for step in steps_meta:
            docs = self.loader.load_topic(step.file)
            prompt = self._build_prompt(working_hexagram, docs, step, accumulated_context)
            response = await self._call_llm(prompt)
            results.append(StepResult(step.step_id, step.topic, response))
            accumulated_context += f"\n### {step.topic}\n{response}\n"

        final = await self._synthesize(working_hexagram, accumulated_context)
        return ChainResult(
            steps=results,
            final_interpretation=final,
            hexagram_context=working_hexagram.to_dict(),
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

        prior_section = prior_context.strip() or "(Chưa có, đây là bước đầu tiên)"
        reference_section = (
            f"=== KIẾN THỨC NỀN (THAM KHẢO) ===\n{self._reference}\n\n" if self._reference else ""
        )
        strength_section = (
            f"=== ĐỘ MẠNH/YẾU HÀO (SPINE + MODIFIERS) ===\n{self._strength_knowledge}\n\n"
            if self._strength_knowledge
            else ""
        )
        structured_block = self._structured_prompt_block(hexagram)

        return f"""\
Bạn đang luận đoán quẻ theo từng khía cạnh.

{reference_section}{strength_section}=== THÔNG TIN QUẺ ===
Nhật thần: {hexagram.nhat_than}
Nguyệt lệnh: {hexagram.nguyet_lenh}
Hào động: {hao_dong_str}
Thế hào: Hào {hexagram.the_vi_tri}
Ứng hào: Hào {hexagram.ung_vi_tri}

{structured_block}=== KIẾN THỨC ({step.topic}) ===
{topic_docs}

=== LUẬN ĐOÁN ĐÃ CÓ ===
{prior_section}

=== NHIỆM VỤ ===
Luận đoán {step.topic} của quẻ này dựa trên kiến thức trên.
Kết hợp với luận đoán đã có để tạo góc nhìn nhất quán.
Trả lời bằng tiếng Việt, súc tích và chính xác.
"""

    async def _synthesize(self, hexagram: IChingResult, accumulated_context: str) -> str:
        structured_block = self._structured_prompt_block(hexagram)
        prompt = f"""\
Dưới đây là toàn bộ luận đoán theo từng khía cạnh của quẻ:

{accumulated_context}

{structured_block}=== NHIỆM VỤ ===
Tổng hợp tất cả các luận đoán trên thành một đoạn văn hoàn chỉnh, mạch lạc.
Trả lời bằng tiếng Việt.
"""
        return await self._call_llm(prompt)
