# I Ching RAG Implementation Plan

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Add a `--rag` flag to the I Ching CLI that runs an I Ching result through a sequential Gemini chain, reasoning step-by-step using a Markdown knowledge base the user writes from books.

**Architecture:** `KnowledgeLoader` reads `00-start.md` (YAML frontmatter listing steps) and per-topic `.md` files. `RAGChain` loops the steps, builds a prompt that accumulates prior context, calls `GeminiTextClient.complete()`, then synthesizes a final interpretation. The old CLI path is untouched; `--rag` activates the new path only.

**Tech Stack:** Python, `GeminiTextClient` (already at `src/enrichment/gemini_text_client.py`), `pyyaml`, `pytest-asyncio` (`asyncio_mode = "auto"`)

---

## ✅ DONE Task 1: Add `KNOWLEDGE_DIR` to `_config.py`

**Files:**
- Modify: `src/iching/_config.py`

**Step 1: Add the constant**

At the bottom of `src/iching/_config.py`, append:

```python
# RAG knowledge base
KNOWLEDGE_DIR: Path = Path(__file__).parent / "knowledge" / "luc-hao"
```

**Step 2: Verify manually**

```python
from src.iching._config import KNOWLEDGE_DIR
print(KNOWLEDGE_DIR)
# Should print: .../src/iching/knowledge/luc-hao
```

**Step 3: Commit**

```bash
git add src/iching/_config.py
git commit -m "feat(rag): add KNOWLEDGE_DIR constant to _config"
```

---

## ✅ DONE Task 2: Create Knowledge Base Skeleton

**Files:**
- Create: `src/iching/knowledge/luc-hao/00-start.md`
- Create: `src/iching/knowledge/luc-hao/01-ban-que.md`
- Create: `src/iching/knowledge/luc-hao/02-hao-dong.md`
- Create: `src/iching/knowledge/luc-hao/03-the-ung.md`
- Create: `src/iching/knowledge/luc-hao/04-luc-than.md`
- Create: `src/iching/knowledge/luc-hao/05-ngu-hanh.md`
- Create: `src/iching/knowledge/luc-hao/06-tong-hop.md`

**Step 1: Create `00-start.md`**

```markdown
---
name: Lục Hào
version: "1.0"
steps:
  - step_id: ban-que
    topic: Bản Quẻ
    file: 01-ban-que.md
    description: Xác định bản quẻ và ý nghĩa tổng quát

  - step_id: hao-dong
    topic: Hào Động
    file: 02-hao-dong.md
    description: Phân tích hào động và ảnh hưởng

  - step_id: the-ung
    topic: Thế Hào và Ứng Hào
    file: 03-the-ung.md
    description: Xác định vị trí thế hào, ứng hào và quan hệ

  - step_id: luc-than
    topic: Lục Thân
    file: 04-luc-than.md
    description: Phân tích lục thân trên các hào

  - step_id: ngu-hanh
    topic: Ngũ Hành Sinh Khắc
    file: 05-ngu-hanh.md
    description: Phân tích tương tác ngũ hành

  - step_id: tong-hop
    topic: Tổng Hợp
    file: 06-tong-hop.md
    description: Hướng dẫn tổng hợp toàn bộ để đưa ra luận đoán cuối
---
```

**Step 2: Create skeleton topic files**

Each of `01-ban-que.md` through `06-tong-hop.md` gets a placeholder (user fills content from books):

```markdown
# [Tên chủ đề]

<!-- TODO: Điền kiến thức từ sách vào đây -->
```

For example `01-ban-que.md`:

```markdown
# Bản Quẻ

<!-- TODO: Điền kiến thức từ sách về bản quẻ vào đây -->
```

Repeat for `02` through `06` with their respective topic names.

**Step 3: Commit**

```bash
git add src/iching/knowledge/
git commit -m "feat(rag): add knowledge base skeleton for luc-hao"
```

---

## ✅ DONE Task 3: Implement `KnowledgeLoader`

**Files:**
- Create: `src/iching/rag/__init__.py`
- Create: `src/iching/rag/knowledge_loader.py`
- Create: `tests/iching/rag/__init__.py`
- Create: `tests/iching/rag/test_knowledge_loader.py`

**Step 1: Write the failing tests**

```python
# tests/iching/rag/test_knowledge_loader.py
from __future__ import annotations

from pathlib import Path
import textwrap
import pytest

from src.iching.rag.knowledge_loader import KnowledgeLoader, ReasoningStep


@pytest.fixture
def kb_dir(tmp_path: Path) -> Path:
    """Minimal knowledge base in a temp directory."""
    start = textwrap.dedent("""\
        ---
        name: Test
        version: "1.0"
        steps:
          - step_id: step-one
            topic: Topic One
            file: 01-topic.md
            description: First step
        ---
    """)
    (tmp_path / "00-start.md").write_text(start, encoding="utf-8")
    (tmp_path / "01-topic.md").write_text("# Topic One\nContent here.", encoding="utf-8")
    return tmp_path


def test_load_steps_returns_reasoning_steps(kb_dir: Path) -> None:
    loader = KnowledgeLoader(kb_dir)
    steps = loader.load_steps()
    assert len(steps) == 1
    assert steps[0] == ReasoningStep(
        step_id="step-one",
        topic="Topic One",
        file="01-topic.md",
        description="First step",
    )


def test_load_topic_returns_file_contents(kb_dir: Path) -> None:
    loader = KnowledgeLoader(kb_dir)
    content = loader.load_topic("01-topic.md")
    assert "Content here." in content


def test_load_steps_preserves_order(tmp_path: Path) -> None:
    start = textwrap.dedent("""\
        ---
        name: Test
        version: "1.0"
        steps:
          - step_id: a
            topic: A
            file: a.md
            description: step A
          - step_id: b
            topic: B
            file: b.md
            description: step B
        ---
    """)
    (tmp_path / "00-start.md").write_text(start, encoding="utf-8")
    (tmp_path / "a.md").write_text("A", encoding="utf-8")
    (tmp_path / "b.md").write_text("B", encoding="utf-8")
    loader = KnowledgeLoader(tmp_path)
    steps = loader.load_steps()
    assert [s.step_id for s in steps] == ["a", "b"]
```

**Step 2: Run to verify failure**

```bash
pytest tests/iching/rag/test_knowledge_loader.py -v
```
Expected: `ModuleNotFoundError: No module named 'src.iching.rag'`

**Step 3: Create `__init__.py` files**

`src/iching/rag/__init__.py` — empty file.
`tests/iching/rag/__init__.py` — empty file.

**Step 4: Implement `knowledge_loader.py`**

```python
# src/iching/rag/knowledge_loader.py
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import yaml  # type: ignore[import-untyped]


@dataclass(frozen=True)
class ReasoningStep:
    step_id: str
    topic: str
    file: str
    description: str


class KnowledgeLoader:
    def __init__(self, knowledge_dir: Path) -> None:
        self.knowledge_dir = knowledge_dir

    def load_steps(self) -> list[ReasoningStep]:
        """Parse 00-start.md YAML frontmatter and return ordered steps."""
        start_file = self.knowledge_dir / "00-start.md"
        content = start_file.read_text(encoding="utf-8")
        _, frontmatter, _ = content.split("---", 2)
        meta: dict[str, object] = yaml.safe_load(frontmatter)
        return [ReasoningStep(**s) for s in meta["steps"]]  # type: ignore[arg-type]

    def load_topic(self, filename: str) -> str:
        """Return full text of a topic MD file."""
        return (self.knowledge_dir / filename).read_text(encoding="utf-8")
```

**Step 5: Run tests to verify pass**

```bash
pytest tests/iching/rag/test_knowledge_loader.py -v
```
Expected: 3 PASSED

**Step 6: Commit**

```bash
git add src/iching/rag/ tests/iching/rag/
git commit -m "feat(rag): implement KnowledgeLoader with YAML frontmatter parsing"
```

---

## ✅ DONE Task 4: Implement `RAGChain` data models

**Files:**
- Create: `src/iching/rag/chain.py` (data models only first)
- Modify: `tests/iching/rag/test_chain.py` (new file)

**Step 1: Write failing tests for data models**

```python
# tests/iching/rag/test_chain.py
from __future__ import annotations

from src.iching.rag.chain import StepResult, ChainResult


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
```

**Step 2: Run to verify failure**

```bash
pytest tests/iching/rag/test_chain.py -v
```
Expected: `ImportError`

**Step 3: Implement data models in `chain.py`**

```python
# src/iching/rag/chain.py
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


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
```

**Step 4: Run to verify pass**

```bash
pytest tests/iching/rag/test_chain.py -v
```
Expected: 2 PASSED

**Step 5: Commit**

```bash
git add src/iching/rag/chain.py tests/iching/rag/test_chain.py
git commit -m "feat(rag): add StepResult and ChainResult data models"
```

---

## ✅ DONE Task 5: Implement `RAGChain.run()`

**Files:**
- Modify: `src/iching/rag/chain.py`
- Modify: `tests/iching/rag/test_chain.py`

**Step 1: Write failing tests for `RAGChain.run()`**

Add to `tests/iching/rag/test_chain.py`:

```python
from __future__ import annotations

import textwrap
from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest

from src.iching.core.data_models import HaoInfo, IChingResult
from src.iching.rag.chain import RAGChain, ChainResult


FAKE_RESULT = IChingResult(
    nhat_than="Suu-Tho",
    nguyet_lenh="Ty-Thuy",
    que_trai=[HaoInfo(hao=i, luc_than="The Tai", can_chi="Ty-Thuy") for i in range(1, 7)],
    que_phai=[HaoInfo(hao=i, luc_than="The Tai", can_chi="Ty-Thuy", luc_thu="Thanh Long") for i in range(1, 7)],
    the_vi_tri=1,
    ung_vi_tri=4,
)


@pytest.fixture
def kb_dir(tmp_path: Path) -> Path:
    start = textwrap.dedent("""\
        ---
        name: Test
        version: "1.0"
        steps:
          - step_id: ban-que
            topic: Bản Quẻ
            file: 01-ban-que.md
            description: Xác định bản quẻ
        ---
    """)
    (tmp_path / "00-start.md").write_text(start, encoding="utf-8")
    (tmp_path / "01-ban-que.md").write_text("# Bản Quẻ\nKiến thức về bản quẻ.", encoding="utf-8")
    return tmp_path


async def test_run_returns_chain_result(kb_dir: Path) -> None:
    mock_complete = AsyncMock(side_effect=["Luận đoán bản quẻ.", "Tổng hợp cuối."])

    with patch("src.iching.rag.chain.GeminiTextClient") as MockClient:
        MockClient.return_value.complete = mock_complete
        chain = RAGChain(knowledge_dir=kb_dir, gemini_api_key="fake-key")
        result = await chain.run(FAKE_RESULT)

    assert isinstance(result, ChainResult)
    assert len(result.steps) == 1
    assert result.steps[0].step_id == "ban-que"
    assert result.steps[0].reasoning == "Luận đoán bản quẻ."
    assert result.final_interpretation == "Tổng hợp cuối."
    assert result.hexagram_context == FAKE_RESULT.to_dict()


async def test_run_accumulates_context(kb_dir: Path) -> None:
    """Verify the second Gemini call (synthesize) receives accumulated context."""
    captured_prompts: list[str] = []

    async def capture(prompt: str) -> str:
        captured_prompts.append(prompt)
        return f"response-{len(captured_prompts)}"

    with patch("src.iching.rag.chain.GeminiTextClient") as MockClient:
        MockClient.return_value.complete = capture
        chain = RAGChain(knowledge_dir=kb_dir, gemini_api_key="fake-key")
        await chain.run(FAKE_RESULT)

    # Second call (synthesize) should contain output from first step
    assert "response-1" in captured_prompts[1]
```

**Step 2: Run to verify failure**

```bash
pytest tests/iching/rag/test_chain.py -v
```
Expected: `ImportError: cannot import name 'RAGChain'`

**Step 3: Implement `RAGChain` in `chain.py`**

Append to `src/iching/rag/chain.py`:

```python
from src.iching.core.data_models import IChingResult
from src.iching.rag.knowledge_loader import KnowledgeLoader, ReasoningStep
from src.enrichment.gemini_text_client import GeminiTextClient


class RAGChain:
    def __init__(self, knowledge_dir: Path, gemini_api_key: str) -> None:
        self.loader = KnowledgeLoader(knowledge_dir)
        self.gemini = GeminiTextClient(api_key=gemini_api_key)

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

        return f"""\
Bạn đang luận đoán quẻ theo từng khía cạnh.

=== THÔNG TIN QUẺ ===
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
```

**Step 4: Run tests**

```bash
pytest tests/iching/rag/ -v
```
Expected: all PASSED

**Step 5: Commit**

```bash
git add src/iching/rag/chain.py tests/iching/rag/test_chain.py
git commit -m "feat(rag): implement RAGChain with sequential step execution and context accumulation"
```

---

## ✅ DONE Task 6: Update CLI with `--rag` flag

**Files:**
- Modify: `src/iching/cli/main.py`
- Create: `tests/iching/test_cli_rag.py`

**Step 1: Write failing test**

```python
# tests/iching/test_cli_rag.py
from __future__ import annotations

import json
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from src.iching.core.data_models import HaoInfo, IChingResult
from src.iching.rag.chain import ChainResult, StepResult


FAKE_RESULT = IChingResult(
    nhat_than="Suu-Tho",
    nguyet_lenh="Ty-Thuy",
    que_trai=[HaoInfo(hao=i, luc_than="The Tai", can_chi="Ty-Thuy") for i in range(1, 7)],
    que_phai=[HaoInfo(hao=i, luc_than="The Tai", can_chi="Ty-Thuy", luc_thu="Thanh Long") for i in range(1, 7)],
    the_vi_tri=1,
    ung_vi_tri=4,
)

FAKE_CHAIN_RESULT = ChainResult(
    steps=[StepResult(step_id="ban-que", topic="Bản Quẻ", reasoning="Luận đoán A")],
    final_interpretation="Tổng hợp cuối.",
    hexagram_context=FAKE_RESULT.to_dict(),
)


async def test_run_rag_prints_json(capsys: pytest.CaptureFixture[str]) -> None:
    with (
        patch("src.iching.cli.main.prepare_hexagram", return_value=MagicMock()),
        patch("src.iching.cli.main.PlaywrightIChingClient") as MockClient,
        patch("src.iching.cli.main.RAGChain") as MockChain,
        patch.dict("os.environ", {"GEMINI_TEXT_API_KEY": "fake-key"}),
    ):
        MockClient.return_value.fetch_result = AsyncMock(return_value=FAKE_RESULT)
        MockChain.return_value.run = AsyncMock(return_value=FAKE_CHAIN_RESULT)

        from src.iching.cli.main import _run
        await _run(use_rag=True)

    captured = capsys.readouterr()
    output = json.loads(captured.out)
    assert output["interpretation"] == "Tổng hợp cuối."
    assert output["steps"][0]["topic"] == "Bản Quẻ"


async def test_run_without_rag_unchanged(capsys: pytest.CaptureFixture[str]) -> None:
    with (
        patch("src.iching.cli.main.prepare_hexagram", return_value=MagicMock()),
        patch("src.iching.cli.main.PlaywrightIChingClient") as MockClient,
    ):
        MockClient.return_value.fetch_result = AsyncMock(return_value=FAKE_RESULT)

        from src.iching.cli.main import _run
        await _run(use_rag=False)

    captured = capsys.readouterr()
    output = json.loads(captured.out)
    # Old path: raw IChingResult dict — no "interpretation" key
    assert "nhat_than" in output
    assert "interpretation" not in output
```

**Step 2: Run to verify failure**

```bash
pytest tests/iching/test_cli_rag.py -v
```
Expected: `TypeError: _run() got an unexpected keyword argument 'use_rag'`

**Step 3: Update `src/iching/cli/main.py`**

Replace `_run` and `main` and `__main__` block:

```python
import os  # add to existing imports at top

from src.iching.rag.chain import RAGChain  # add after existing imports
from src.iching._config import KNOWLEDGE_DIR  # add after existing imports


async def _run(*, no_fallback: bool = False, use_rag: bool = False) -> None:
    line_info = prepare_hexagram()
    client = PlaywrightIChingClient(enable_legacy_image_fallback=not no_fallback)
    result = await client.fetch_result(line_info)

    if use_rag:
        api_key = os.environ["GEMINI_TEXT_API_KEY"]
        chain = RAGChain(knowledge_dir=KNOWLEDGE_DIR, gemini_api_key=api_key)
        rag_result = await chain.run(result)
        print(json.dumps({
            "hexagram": result.to_dict(),
            "interpretation": rag_result.final_interpretation,
            "steps": [
                {"topic": s.topic, "reasoning": s.reasoning}
                for s in rag_result.steps
            ],
        }, ensure_ascii=False, indent=2))
    else:
        print(json.dumps(result.to_dict(), ensure_ascii=False, indent=2))


def main(*, no_fallback: bool = False, use_rag: bool = False) -> None:
    ensure_utf8_stdout()
    _log.info("=== BAT DAU QUY TRINH I CHING (PLAYWRIGHT) ===")
    try:
        asyncio.run(_run(no_fallback=no_fallback, use_rag=use_rag))
        _log.info("=== HOAN THANH QUY TRINH ===")
    except Exception as exc:
        _log.error(f"Loi khi xu ly I Ching: {exc}")
        traceback.print_exc()
        raise SystemExit(1) from exc


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="I Ching CLI (Playwright + DOM parser)"
    )
    parser.add_argument(
        "--no-fallback",
        action="store_true",
        help="Disable legacy Gemini image fallback when result is image-only",
    )
    parser.add_argument(
        "--rag",
        action="store_true",
        help="Run I Ching result through RAG sequential chain for deep interpretation",
    )
    args = parser.parse_args()
    main(no_fallback=args.no_fallback, use_rag=args.rag)
```

**Step 4: Run all tests**

```bash
pytest tests/iching/ -v
```
Expected: all PASSED (no regressions)

**Step 5: Commit**

```bash
git add src/iching/cli/main.py tests/iching/test_cli_rag.py
git commit -m "feat(rag): add --rag flag to CLI; wire RAGChain into _run"
```

---

## ✅ DONE Task 7: Full test run + verify

**Step 1: Run full test suite**

```bash
pytest tests/ -v --tb=short
```
Expected: all PASSED, no regressions

**Step 2: Smoke-check CLI help**

```bash
python -m src.iching.cli.main --help
```
Expected: output includes `--rag` flag description.

**Step 3: Final commit if anything was missed**

```bash
git add -p
git commit -m "chore(rag): cleanup after full test run"
```

---

## Quick Reference

| Component | File | Key class/fn |
|---|---|---|
| Config | `src/iching/_config.py` | `KNOWLEDGE_DIR` |
| Knowledge index | `src/iching/knowledge/luc-hao/00-start.md` | YAML frontmatter |
| Loader | `src/iching/rag/knowledge_loader.py` | `KnowledgeLoader`, `ReasoningStep` |
| Chain | `src/iching/rag/chain.py` | `RAGChain`, `ChainResult`, `StepResult` |
| Gemini | `src/enrichment/gemini_text_client.py` | `GeminiTextClient.complete()` — **reuse, don't recreate** |
| CLI | `src/iching/cli/main.py` | `_run(use_rag=True)` |
| Tests | `tests/iching/rag/`, `tests/iching/test_cli_rag.py` | |
