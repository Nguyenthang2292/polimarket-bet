from __future__ import annotations

import asyncio
from dataclasses import dataclass
from pathlib import Path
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

    async def complete(self, prompt: str) -> str:
        return await self.gemini.complete(prompt)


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


def _write_betting_kb(tmp_path: Path, *, include_extra_steps: bool = False) -> Path:
    kb_dir = tmp_path / "betting-kb"
    kb_dir.mkdir(parents=True, exist_ok=True)

    steps = [
        (
            "tong-quan",
            "Tong Quan",
            "00-tong-quan.md",
            "Tong quan",
        ),
        (
            "tai-o-the-cung",
            "Tai o The Cung",
            "01-tai-o-the-cung.md",
            "Tai o the",
        ),
        (
            "tai-o-ung-cung",
            "Tai o Ung Cung",
            "02-tai-o-ung-cung.md",
            "Tai o ung",
        ),
        (
            "tai-dong-sinh-nguoi-khac",
            "Tai Dong Sinh Nguoi Khac",
            "03-tai-dong-sinh-nguoi-khac.md",
            "Tai dong",
        ),
        (
            "quan-huynh-cung-dong",
            "Quan Huynh Cung Dong",
            "04-quan-huynh-cung-dong.md",
            "Quan huynh",
        ),
    ]

    if include_extra_steps:
        steps.extend(
            [
                ("xo-so-ve-so", "Xo So", "05-xo-so-ve-so.md", "Xo so"),
                ("tim-ma-so", "Tim Ma So", "06-tim-ma-so.md", "Tim ma"),
            ]
        )

    lines = ["---", "name: Test Betting", 'version: "1.0"', "steps:"]
    for step_id, topic, filename, description in steps:
        lines.extend(
            [
                f"  - step_id: {step_id}",
                f"    topic: {topic}",
                f"    file: {filename}",
                f"    description: {description}",
            ]
        )
    lines.append("---")
    (kb_dir / "00-start.md").write_text("\n".join(lines) + "\n", encoding="utf-8")

    for step_id, topic, filename, _description in steps:
        (kb_dir / filename).write_text(f"# {topic}\nDOC:{step_id}\n", encoding="utf-8")

    return kb_dir


class _ParallelLLM:
    def __init__(self) -> None:
        self.started_steps: list[str] = []
        self.started_parallel: list[str] = []
        self.finished_parallel: list[str] = []
        self.prompts_by_topic: dict[str, str] = {}
        self.parallel_started = asyncio.Event()
        self._allow_parallel_finish = asyncio.Event()

    @staticmethod
    def _topic_from_prompt(prompt: str) -> str:
        marker = "=== KIEN THUC ("
        start = prompt.index(marker) + len(marker)
        end = prompt.index(") ===", start)
        return prompt[start:end]

    async def complete(self, prompt: str) -> str:
        if "Tong hop tat ca cac luan doan tren thanh" in prompt:
            return "tong-hop-cuoi"

        topic = self._topic_from_prompt(prompt)
        self.prompts_by_topic[topic] = prompt
        self.started_steps.append(topic)

        if topic == "Tong Quan":
            return "resp-tong-quan"

        self.started_parallel.append(topic)
        if len(self.started_parallel) == 4:
            self.parallel_started.set()

        await self._allow_parallel_finish.wait()
        self.finished_parallel.append(topic)
        return f"resp-{topic}"

    def release_parallel(self) -> None:
        self._allow_parallel_finish.set()


class _DeadlineThenSuccessLLM:
    def __init__(self) -> None:
        self.calls = 0

    async def complete(self, prompt: str) -> str:
        self.calls += 1
        if self.calls == 1:
            raise RuntimeError(
                "504 DEADLINE_EXCEEDED. {'error': {'code': 504, 'status': 'DEADLINE_EXCEEDED'}}"
            )

        if "Tong hop tat ca cac luan doan tren thanh" in prompt:
            return "tong-hop-cuoi"
        return "resp-tong-quan"


@pytest.mark.anyio
async def test_non_streaming_chain_runs_first_step_then_parallel(tmp_path: Path) -> None:
    kb_dir = _write_betting_kb(tmp_path, include_extra_steps=True)
    llm = _ParallelLLM()
    chain = filter_module._NonStreamingRAGChain(
        knowledge_dir=kb_dir,
        llm_client=llm,
        base_knowledge_dir=kb_dir,
        allowed_step_ids=filter_module._CASINO_STEP_IDS,
    )

    task = asyncio.create_task(chain.run(_result()))
    await asyncio.wait_for(llm.parallel_started.wait(), timeout=1.0)

    assert llm.started_steps[0] == "Tong Quan"
    assert llm.started_parallel == [
        "Tai o The Cung",
        "Tai o Ung Cung",
        "Tai Dong Sinh Nguoi Khac",
        "Quan Huynh Cung Dong",
    ]
    assert llm.finished_parallel == []

    for topic in llm.started_parallel:
        assert "resp-tong-quan" in llm.prompts_by_topic[topic]

    llm.release_parallel()
    chain_result = await asyncio.wait_for(task, timeout=1.0)

    assert [step.step_id for step in chain_result.steps] == [
        "tong-quan",
        "tai-o-the-cung",
        "tai-o-ung-cung",
        "tai-dong-sinh-nguoi-khac",
        "quan-huynh-cung-dong",
    ]
    assert chain_result.final_interpretation == "tong-hop-cuoi"


@pytest.mark.anyio
async def test_non_streaming_chain_handles_single_step(tmp_path: Path) -> None:
    kb_dir = _write_betting_kb(tmp_path)
    llm = _LLM(["resp-tong-quan", "tong-hop-cuoi"])
    chain = filter_module._NonStreamingRAGChain(
        knowledge_dir=kb_dir,
        llm_client=llm,
        base_knowledge_dir=kb_dir,
        allowed_step_ids={"tong-quan"},
    )

    chain_result = await chain.run(_result())

    assert [step.step_id for step in chain_result.steps] == ["tong-quan"]
    assert chain_result.steps[0].reasoning == "resp-tong-quan"
    assert chain_result.final_interpretation == "tong-hop-cuoi"


@pytest.mark.anyio
async def test_non_streaming_chain_retries_deadline_exceeded(tmp_path: Path) -> None:
    kb_dir = _write_betting_kb(tmp_path)
    llm = _DeadlineThenSuccessLLM()
    chain = filter_module._NonStreamingRAGChain(
        knowledge_dir=kb_dir,
        llm_client=llm,
        base_knowledge_dir=kb_dir,
        allowed_step_ids={"tong-quan"},
    )

    chain_result = await chain.run(_result())

    assert llm.calls == 3
    assert [step.step_id for step in chain_result.steps] == ["tong-quan"]
    assert chain_result.steps[0].reasoning == "resp-tong-quan"
    assert chain_result.final_interpretation == "tong-hop-cuoi"
