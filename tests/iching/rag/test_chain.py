from __future__ import annotations

from pathlib import Path
import textwrap
from unittest.mock import AsyncMock, patch

import pytest

from src.iching.core.data_models import HaoInfo, IChingResult
from src.iching.rag.chain import ChainResult, RAGChain, StepResult


def test_step_result_fields() -> None:
    sr = StepResult(step_id="ban-que", topic="Bản Quẻ", reasoning="Quẻ Càn thuần dương.")
    assert sr.step_id == "ban-que"
    assert sr.reasoning == "Quẻ Càn thuần dương."


def test_chain_result_fields() -> None:
    sr = StepResult(step_id="ban-que", topic="Bản Quẻ", reasoning="Luận đoán A")
    cr = ChainResult(
        steps=[sr],
        final_interpretation="Tổng hợp cuối cùng.",
        hexagram_context={"nhat_than": "Suu-Tho"},
    )
    assert cr.final_interpretation == "Tổng hợp cuối cùng."
    assert len(cr.steps) == 1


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
def kb_dir(tmp_path: Path) -> Path:
    start = textwrap.dedent(
        """\
        ---
        name: Test
        version: "1.0"
        steps:
          - step_id: ban-que
            topic: Bản Quẻ
            file: 01-ban-que.md
            description: Xác định bản quẻ
        ---
    """
    )
    (tmp_path / "00-start.md").write_text(start, encoding="utf-8")
    (tmp_path / "01-ban-que.md").write_text("# Bản Quẻ\nKiến thức về bản quẻ.", encoding="utf-8")
    return tmp_path


@pytest.mark.anyio
async def test_run_returns_chain_result(kb_dir: Path) -> None:
    mock_complete = AsyncMock(side_effect=["Luận đoán bản quẻ.", "Tổng hợp cuối."])

    with patch("src.iching.rag.chain.GeminiTextClient") as mock_client:
        mock_client.return_value.complete = mock_complete
        chain = RAGChain(knowledge_dir=kb_dir, gemini_api_key="fake-key")
        result = await chain.run(FAKE_RESULT)

    assert isinstance(result, ChainResult)
    assert len(result.steps) == 1
    assert result.steps[0].step_id == "ban-que"
    assert result.steps[0].reasoning == "Luận đoán bản quẻ."
    assert result.final_interpretation == "Tổng hợp cuối."
    assert result.hexagram_context == FAKE_RESULT.to_dict()


@pytest.mark.anyio
async def test_run_accumulates_context(kb_dir: Path) -> None:
    """Verify the second Gemini call (synthesize) receives accumulated context."""
    captured_prompts: list[str] = []

    async def capture(prompt: str) -> str:
        captured_prompts.append(prompt)
        return f"response-{len(captured_prompts)}"

    with patch("src.iching.rag.chain.GeminiTextClient") as mock_client:
        mock_client.return_value.complete = capture
        chain = RAGChain(knowledge_dir=kb_dir, gemini_api_key="fake-key")
        await chain.run(FAKE_RESULT)

    assert "response-1" in captured_prompts[1]
