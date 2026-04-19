from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(slots=True)
class WalletCopyTableState:
    page: int = 1
    page_size: int = 50
    total: int = 0
    has_more: bool = False
    search: str = ""
    preset: str = "all"
    sort: list[dict[str, str]] = field(default_factory=list)
    loading: bool = False
    error: str = ""

    def to_query_payload(self) -> dict[str, Any]:
        return {
            "page": int(self.page),
            "page_size": int(self.page_size),
            "sort": list(self.sort),
            "filter": {"search": self.search, "preset": self.preset},
        }
