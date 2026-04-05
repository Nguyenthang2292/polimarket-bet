from __future__ import annotations

from dataclasses import dataclass


@dataclass
class CancelAllResult:
    canceled: list[str]
    not_canceled: dict[str, str]
    success: bool
    error: str | None = None
