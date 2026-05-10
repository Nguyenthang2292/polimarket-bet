from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .orchestrator import HermesOrchestrator

__all__ = ["HermesOrchestrator"]


def __getattr__(name: str) -> object:
    if name == "HermesOrchestrator":
        from .orchestrator import HermesOrchestrator

        return HermesOrchestrator
    raise AttributeError(name)
