from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import pytest

from src.iching.core.data_models import HaoInfo, IChingResult
from src.iching.rag.chain import ChainResult
import src.iching.filter as filter_module


@dataclass
class _Bus:
    events: list[tuple[str, Any]]

    def publish(self, event_type: str, payload: Any = None) -> None:
        self.events.append((event_type, payload))


class _LLM:
    def __init__(self, responses: list[str]) -> None:
        self._responses = list(responses)
        self.prompts: list[str] = []

    async def complete(self, prompt: str) -> str:
        self.prompts.append(prompt)
        if not self._responses:
            return ""
        return self._responses.pop(0)


def _result() -> IChingResult:
    return IChingResult(
        nhat_than="Giap Ty",
        nguyet_lenh="Mao",
        que_trai=[HaoInfo(hao=i, luc_than="The Tai", can_chi="Ty-Thuy") for i in range(1, 7)],
        que_phai=[
            HaoInfo(
                hao=i,
                luc_than="The Tai",
                can_chi="Ty-Thuy",
                is_dong=i in {2, 5},
            )
            for i in range(1, 7)
        ],
        the_vi_tri=2,
        ung_vi_tri=5,
    )


class _FakeChain:
    def __init__(self, *, llm_client: Any, **_kwargs: Any) -> None:
        self.gemini = llm_client

    async def run(self, _iching_result: IChingResult) -> ChainResult:
        return ChainResult(
            steps=[],
            final_interpretation="Tong hop",
            hexagram_context={},
        )


@pytest.mark.anyio
async def test_check_candidate_returns_true_on_yes(monkeypatch: pytest.MonkeyPatch) -> None:
    bus = _Bus(events=[])
    llm = _LLM(["YES"])

    monkeypatch.setattr(filter_module, "prepare_hexagram", lambda: [{"is_solid": True, "is_red": False}] * 6)
    monkeypatch.setattr(filter_module, "an_que", lambda _lines, _moving: _result())
    monkeypatch.setattr(filter_module, "_NonStreamingRAGChain", _FakeChain)

    iching_filter = filter_module.IChingFilter(llm_client=llm, bus=bus)
    approved = await iching_filter.check_candidate("MKT-YES")

    assert approved is True
    assert len(bus.events) == 1
    event_type, payload = bus.events[0]
    assert event_type == "ICHING_RESULT"
    assert payload["market_id"] == "MKT-YES"
    assert payload["verdict"] == "YES"
    assert payload["dong_haos"] == ["2", "5"]
    assert payload["error"] is None


@pytest.mark.anyio
async def test_check_candidate_returns_false_on_no(monkeypatch: pytest.MonkeyPatch) -> None:
    bus = _Bus(events=[])
    llm = _LLM(["NO"])

    monkeypatch.setattr(filter_module, "prepare_hexagram", lambda: [{"is_solid": True, "is_red": False}] * 6)
    monkeypatch.setattr(filter_module, "an_que", lambda _lines, _moving: _result())
    monkeypatch.setattr(filter_module, "_NonStreamingRAGChain", _FakeChain)

    iching_filter = filter_module.IChingFilter(llm_client=llm, bus=bus)
    approved = await iching_filter.check_candidate("MKT-NO")

    assert approved is False
    assert len(bus.events) == 1
    event_type, payload = bus.events[0]
    assert event_type == "ICHING_RESULT"
    assert payload["market_id"] == "MKT-NO"
    assert payload["verdict"] == "NO"
    assert payload["error"] is None


@pytest.mark.anyio
async def test_check_candidate_fail_closed_on_chain_error(monkeypatch: pytest.MonkeyPatch) -> None:
    class _FailingChain(_FakeChain):
        async def run(self, _iching_result: IChingResult) -> ChainResult:
            raise TimeoutError("request timed out")

    bus = _Bus(events=[])
    llm = _LLM([])

    monkeypatch.setattr(filter_module, "prepare_hexagram", lambda: [{"is_solid": True, "is_red": False}] * 6)
    monkeypatch.setattr(filter_module, "an_que", lambda _lines, _moving: _result())
    monkeypatch.setattr(filter_module, "_NonStreamingRAGChain", _FailingChain)

    iching_filter = filter_module.IChingFilter(llm_client=llm, bus=bus)
    approved = await iching_filter.check_candidate("MKT-ERR")

    assert approved is False
    assert len(bus.events) == 1
    event_type, payload = bus.events[0]
    assert event_type == "ICHING_RESULT"
    assert payload["market_id"] == "MKT-ERR"
    assert payload["verdict"] == "NO"
    assert "TimeoutError" in str(payload["error"])
