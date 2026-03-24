from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, cast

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
        meta = cast(dict[str, object], yaml.safe_load(frontmatter))
        raw_steps = cast(list[dict[str, Any]], meta["steps"])
        return [ReasoningStep(**step) for step in raw_steps]

    def load_topic(self, filename: str) -> str:
        """Return full text of a topic MD file."""
        return (self.knowledge_dir / filename).read_text(encoding="utf-8")

    def load_reference(self) -> str:
        """Return concatenated text of all .md files in the reference/ subdirectory."""
        ref_dir = self.knowledge_dir / "reference"
        if not ref_dir.is_dir():
            return ""
        parts = []
        for path in sorted(ref_dir.glob("*.md")):
            parts.append(path.read_text(encoding="utf-8"))
        return "\n\n".join(parts)

    def load_named_files(self, filenames: list[str]) -> str:
        """Return concatenated text of specific named files from knowledge_dir.

        Files that do not exist are silently skipped.
        """
        parts = []
        for filename in filenames:
            path = self.knowledge_dir / filename
            if path.exists():
                parts.append(path.read_text(encoding="utf-8"))
        return "\n\n".join(parts)

