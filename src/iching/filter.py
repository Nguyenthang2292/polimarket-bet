from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, Protocol

from src.iching._config import KNOWLEDGE_DIR
from src.iching.core.data_models import IChingResult
from src.iching.core.hexagram import prepare_hexagram
from src.iching.rag.chain import ChainResult, RAGChain, StepResult

_log = logging.getLogger(__name__)

_BETTING_KNOWLEDGE_DIR: Path = KNOWLEDGE_DIR / "predict" / "betting"
_CASINO_STEP_IDS: set[str] = {
    "tong-quan",
    "tai-o-the-cung",
    "tai-o-ung-cung",
    "tai-dong-sinh-nguoi-khac",
    "quan-huynh-cung-dong",
}


class _EventBusLike(Protocol):
    def publish(self, event_type: str, payload: Any = None) -> None: ...


def an_que(lines: list[int], moving: list[bool]) -> IChingResult:
    from src.iching.core.local_builder import an_que as _an_que

    return _an_que(lines, moving)


class _NonStreamingRAGChain(RAGChain):
    """Non-streaming chain with step filtering, mirroring script-level streaming pattern."""

    def __init__(self, *, allowed_step_ids: set[str], **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self._allowed_step_ids = allowed_step_ids

    async def run(self, iching_result: IChingResult) -> ChainResult:
        working_hexagram = self._ensure_structured_signals(iching_result)
        all_steps = self.loader.load_steps()
        steps_meta = [step for step in all_steps if step.step_id in self._allowed_step_ids]
        total = len(steps_meta)
        _log.info("I-Ching: bat dau phan tich %d buoc", total)

        results: list[StepResult] = []
        accumulated_context = ""

        for idx, step in enumerate(steps_meta, start=1):
            _log.info("I-Ching [%d/%d] Dang phan tich: %s ...", idx, total, step.topic)
            docs = self.loader.load_topic(step.file)
            prompt = self._build_prompt(working_hexagram, docs, step, accumulated_context)
            response = await self.gemini.complete(prompt)
            step_result = StepResult(step.step_id, step.topic, response)
            results.append(step_result)
            accumulated_context += f"\n### {step.topic}\n{response}\n"
            _log.info("I-Ching [%d/%d] Hoan tat: %s", idx, total, step.topic)

        _log.info("I-Ching: tong hop ket qua cuoi cung tu %d buoc phan tich ...", total)
        final = await self._synthesize(working_hexagram, accumulated_context)
        _log.info("I-Ching: tong hop hoan tat (%d ky tu)", len(final))
        return ChainResult(
            steps=results,
            final_interpretation=final,
            hexagram_context=working_hexagram.to_dict(),
        )


class IChingFilter:
    def __init__(self, *, llm_client: Any, bus: _EventBusLike) -> None:
        self._llm_client = llm_client
        self._bus = bus

    async def check_candidate(self, market_id: str) -> bool:
        result: IChingResult | None = None
        try:
            _log.info("I-Ching: === BAT DAU BOI QUE cho market_id=%s ===", market_id)
            line_info = prepare_hexagram()
            lines = [1 if bool(line["is_solid"]) else 0 for line in line_info]
            moving = [bool(line["is_red"]) for line in line_info]
            result = an_que(lines, moving)

            dong_haos = [h.hao for h in result.que_phai if h.is_dong]
            dong_str = ", ".join(f"hao {h}" for h in dong_haos) if dong_haos else "khong co"
            _log.info(
                "I-Ching: que bat duoc | Nhat than: %s | Nguyet lenh: %s | "
                "The: hao %s | Ung: hao %s | Dong hao: %s",
                result.nhat_than,
                result.nguyet_lenh,
                result.the_vi_tri if result.the_vi_tri is not None else "-",
                result.ung_vi_tri if result.ung_vi_tri is not None else "-",
                dong_str,
            )

            chain = _NonStreamingRAGChain(
                knowledge_dir=_BETTING_KNOWLEDGE_DIR,
                llm_client=self._llm_client,
                base_knowledge_dir=KNOWLEDGE_DIR,
                allowed_step_ids=_CASINO_STEP_IDS,
            )
            chain_result = await chain.run(result)
            final = chain_result.final_interpretation

            verdict_prompt = (
                "Dựa trên phân tích quẻ I Ching (loại cược: Đánh bạc) dưới đây, "
                "hãy đưa ra kết luận CUỐI CÙNG cho quyết định đặt cược:\n\n"
                f"{final}\n\n"
                "Chỉ trả lời đúng 1 từ: YES hoặc NO."
            )
            raw = await chain.gemini.complete(verdict_prompt)
            verdict = "YES" if "YES" in raw.upper() else "NO"
            _log.info(
                "I-Ching: === PHAN QUYET = %s cho market_id=%s === (Nhat than: %s | Nguyet lenh: %s | Dong hao: %s)",
                verdict,
                market_id,
                result.nhat_than,
                result.nguyet_lenh,
                dong_str,
            )

            self._bus.publish(
                "ICHING_RESULT",
                self._event_payload(
                    market_id=market_id,
                    verdict=verdict,
                    result=result,
                    final_interpretation=final,
                    error=None,
                ),
            )
            return verdict == "YES"
        except Exception as exc:
            # Safety-first: fail-closed when LLM/RAG throws.
            _log.warning("iching.filter_failed market_id=%s error=%s", market_id, exc)
            self._bus.publish(
                "ICHING_RESULT",
                self._event_payload(
                    market_id=market_id,
                    verdict="NO",
                    result=result,
                    final_interpretation="I-Ching filter error (fail-closed)",
                    error=f"{type(exc).__name__}: {exc}",
                ),
            )
            return False

    @staticmethod
    def _event_payload(
        *,
        market_id: str,
        verdict: str,
        result: IChingResult | None,
        final_interpretation: str,
        error: str | None,
    ) -> dict[str, Any]:
        if result is None:
            return {
                "market_id": market_id,
                "verdict": verdict,
                "nhat_than": "-",
                "nguyet_lenh": "-",
                "the_vi_tri": None,
                "ung_vi_tri": None,
                "dong_haos": [],
                "final_interpretation": final_interpretation,
                "error": error,
            }

        dong_haos = [str(line.hao) for line in result.que_phai if line.is_dong]
        return {
            "market_id": market_id,
            "verdict": verdict,
            "nhat_than": result.nhat_than,
            "nguyet_lenh": result.nguyet_lenh,
            "the_vi_tri": result.the_vi_tri,
            "ung_vi_tri": result.ung_vi_tri,
            "dong_haos": dong_haos,
            "final_interpretation": final_interpretation,
            "error": error,
        }
