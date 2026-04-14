from __future__ import annotations

import textwrap
from collections.abc import Generator
from pathlib import Path
import shutil
from typing import Any
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from src.iching.core.data_models import HaoInfo, IChingResult
from src.iching.rag.chain import ChainResult, RAGChain, StepResult


class _MockLLM:
    def __init__(self, side_effect: list[str] | None = None) -> None:
        self.complete: Any = AsyncMock(side_effect=side_effect)


def test_step_result_fields() -> None:
    step = StepResult(step_id="ban-que", topic="Ban Que", reasoning="Luan doan A")
    assert step.step_id == "ban-que"
    assert step.reasoning == "Luan doan A"


def test_chain_result_fields() -> None:
    step = StepResult(step_id="ban-que", topic="Ban Que", reasoning="Luan doan A")
    result = ChainResult(
        steps=[step],
        final_interpretation="Tong hop cuoi cung.",
        hexagram_context={"nhat_than": "Suu-Tho"},
    )
    assert result.final_interpretation == "Tong hop cuoi cung."
    assert len(result.steps) == 1


FAKE_RESULT = IChingResult(
    nhat_than="Suu-Tho",
    nguyet_lenh="Ty-Thuy",
    que_trai=[HaoInfo(hao=i, luc_than="The Tai", can_chi="Ty-Thuy") for i in range(1, 7)],
    que_phai=[
        HaoInfo(hao=i, luc_than="The Tai", can_chi="Ty-Thuy", luc_thu="Thanh Long")
        for i in range(1, 7)
    ],
    the_vi_tri=1,
    ung_vi_tri=4,
)


@pytest.fixture
def kb_dir() -> Generator[Path, None, None]:
    tmp_path = Path.cwd() / "tmp_test_kb" / uuid4().hex
    tmp_path.mkdir(parents=True, exist_ok=True)
    start = textwrap.dedent(
        """\
        ---
        name: Test
        version: "1.0"
        steps:
          - step_id: ban-que
            topic: Ban Que
            file: 01-ban-que.md
            description: Xac dinh ban que
        ---
    """
    )
    (tmp_path / "00-start.md").write_text(start, encoding="utf-8")
    (tmp_path / "01-ban-que.md").write_text("# Ban Que\nKnowledge.", encoding="utf-8")
    try:
        yield tmp_path
    finally:
        shutil.rmtree(tmp_path, ignore_errors=True)


@pytest.mark.anyio
async def test_run_returns_chain_result(kb_dir: Path) -> None:
    llm = _MockLLM(side_effect=["Luan doan ban que.", "Tong hop cuoi."])
    chain = RAGChain(knowledge_dir=kb_dir, llm_client=llm)
    result = await chain.run(FAKE_RESULT)

    assert isinstance(result, ChainResult)
    assert len(result.steps) == 1
    assert result.steps[0].step_id == "ban-que"
    assert result.steps[0].reasoning == "Luan doan ban que."
    assert result.final_interpretation == "Tong hop cuoi."
    assert result.hexagram_context["nhat_than"] == "Suu-Tho"
    assert result.hexagram_context["structured_signals"] is not None


@pytest.mark.anyio
async def test_run_keeps_existing_structured_signals(kb_dir: Path) -> None:
    preset_signals = {"schema_version": "preset", "signals": {"custom": True}}
    result_with_signals = IChingResult.from_dict(
        {
            **FAKE_RESULT.to_dict(),
            "structured_signals": preset_signals,
        }
    )

    llm = _MockLLM(side_effect=["Luan doan.", "Tong hop."])
    chain = RAGChain(knowledge_dir=kb_dir, llm_client=llm)
    result = await chain.run(result_with_signals)

    assert result.hexagram_context["structured_signals"] == preset_signals


@pytest.mark.anyio
async def test_run_accumulates_context_and_includes_structured_block(kb_dir: Path) -> None:
    captured_prompts: list[str] = []

    async def capture(prompt: str) -> str:
        captured_prompts.append(prompt)
        return f"response-{len(captured_prompts)}"

    llm = _MockLLM()
    llm.complete = capture
    chain = RAGChain(knowledge_dir=kb_dir, llm_client=llm)
    await chain.run(FAKE_RESULT)

    assert "response-1" in captured_prompts[1]
    assert "TIN HIEU CAU TRUC (JSON)" in captured_prompts[0]
