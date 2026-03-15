from __future__ import annotations

from pathlib import Path
import textwrap

import pytest

from src.iching.rag.knowledge_loader import KnowledgeLoader, ReasoningStep


@pytest.fixture
def kb_dir(tmp_path: Path) -> Path:
    """Minimal knowledge base in a temp directory."""
    start = textwrap.dedent(
        """\
        ---
        name: Test
        version: "1.0"
        steps:
          - step_id: step-one
            topic: Topic One
            file: 01-topic.md
            description: First step
        ---
    """
    )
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
    start = textwrap.dedent(
        """\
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
    """
    )
    (tmp_path / "00-start.md").write_text(start, encoding="utf-8")
    (tmp_path / "a.md").write_text("A", encoding="utf-8")
    (tmp_path / "b.md").write_text("B", encoding="utf-8")
    loader = KnowledgeLoader(tmp_path)
    steps = loader.load_steps()
    assert [s.step_id for s in steps] == ["a", "b"]

