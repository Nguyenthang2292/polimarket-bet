from __future__ import annotations

import json
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from src.iching.core.data_models import HaoInfo, IChingResult
from src.iching.cli import main as cli_main
from src.iching.rag.chain import ChainResult, StepResult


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

FAKE_CHAIN_RESULT = ChainResult(
    steps=[StepResult(step_id="ban-que", topic="Bản Quẻ", reasoning="Luận đoán A")],
    final_interpretation="Tổng hợp cuối.",
    hexagram_context=FAKE_RESULT.to_dict(),
)


@pytest.mark.anyio
async def test_run_rag_prints_json(capsys: pytest.CaptureFixture[str]) -> None:
    with (
        patch.object(cli_main, "prepare_hexagram", return_value=MagicMock()),
        patch.object(cli_main, "PlaywrightIChingClient") as mock_client,
        patch.object(cli_main, "RAGChain") as mock_chain,
        patch.dict("os.environ", {"GEMINI_TEXT_API_KEY": "fake-key"}),
    ):
        mock_client.return_value.fetch_result = AsyncMock(return_value=FAKE_RESULT)
        mock_chain.return_value.run = AsyncMock(return_value=FAKE_CHAIN_RESULT)

        await cli_main._run(use_rag=True)

    captured = capsys.readouterr()
    output = json.loads(captured.out)
    assert output["interpretation"] == "Tổng hợp cuối."
    assert output["steps"][0]["topic"] == "Bản Quẻ"


@pytest.mark.anyio
async def test_run_without_rag_unchanged(capsys: pytest.CaptureFixture[str]) -> None:
    with (
        patch.object(cli_main, "prepare_hexagram", return_value=MagicMock()),
        patch.object(cli_main, "PlaywrightIChingClient") as mock_client,
    ):
        mock_client.return_value.fetch_result = AsyncMock(return_value=FAKE_RESULT)

        await cli_main._run(use_rag=False)

    captured = capsys.readouterr()
    output = json.loads(captured.out)
    assert "nhat_than" in output
    assert "interpretation" not in output
