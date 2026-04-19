from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal, cast

SortDirection = Literal["asc", "desc"]

ALLOWED_PAGE_SIZES: tuple[int, ...] = (25, 50, 100)


def clamp_page_size(value: Any, default: int = 50) -> int:
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        parsed = int(default)
    if parsed in ALLOWED_PAGE_SIZES:
        return parsed
    nearest = min(ALLOWED_PAGE_SIZES, key=lambda size: abs(size - parsed))
    return int(nearest)


def clamp_page(value: Any, default: int = 1) -> int:
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        parsed = int(default)
    return max(1, parsed)


@dataclass(frozen=True, slots=True)
class SortDescriptor:
    column: str
    direction: SortDirection = "asc"

    @classmethod
    def from_mapping(cls, raw: Any) -> SortDescriptor | None:
        if not isinstance(raw, dict):
            return None
        column = str(raw.get("column") or "").strip()
        if not column:
            return None
        direction_raw = str(raw.get("direction") or "asc").strip().lower()
        direction: SortDirection = "desc" if direction_raw == "desc" else "asc"
        return cls(column=column, direction=direction)

    def to_mapping(self) -> dict[str, str]:
        return {"column": self.column, "direction": self.direction}


@dataclass(frozen=True, slots=True)
class TableFilter:
    search: str = ""
    preset: str = "all"
    extras: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_mapping(cls, raw: Any) -> TableFilter:
        if not isinstance(raw, dict):
            return cls()
        mapping = cast(dict[Any, Any], raw)
        search = str(mapping.get("search") or "").strip()
        preset = str(mapping.get("preset") or "all").strip().lower() or "all"
        extras = {
            str(key): value
            for key, value in mapping.items()
            if str(key) not in {"search", "preset"}
        }
        return cls(search=search, preset=preset, extras=extras)

    def to_mapping(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "search": self.search,
            "preset": self.preset,
        }
        payload.update(self.extras)
        return payload


@dataclass(frozen=True, slots=True)
class TableQuery:
    page: int = 1
    page_size: int = 50
    sort: tuple[SortDescriptor, ...] = ()
    filter: TableFilter = field(default_factory=TableFilter)

    @classmethod
    def from_mapping(cls, raw: Any) -> TableQuery:
        if not isinstance(raw, dict):
            return cls()
        mapping = cast(dict[Any, Any], raw)
        page = clamp_page(mapping.get("page"), default=1)
        page_size = clamp_page_size(mapping.get("page_size"), default=50)
        sort_raw = mapping.get("sort")
        sort_items: list[SortDescriptor] = []
        if isinstance(sort_raw, list):
            for item in sort_raw:
                descriptor = SortDescriptor.from_mapping(item)
                if descriptor is not None:
                    sort_items.append(descriptor)
        filter_state = TableFilter.from_mapping(mapping.get("filter"))
        return cls(
            page=page,
            page_size=page_size,
            sort=tuple(sort_items),
            filter=filter_state,
        )

    def to_mapping(self) -> dict[str, Any]:
        return {
            "page": self.page,
            "page_size": self.page_size,
            "sort": [descriptor.to_mapping() for descriptor in self.sort],
            "filter": self.filter.to_mapping(),
        }


@dataclass(frozen=True, slots=True)
class PageSnapshot:
    items: list[dict[str, Any]]
    total: int
    page: int
    page_size: int
    has_more: bool
    sort: tuple[SortDescriptor, ...] = ()
    filter: TableFilter = field(default_factory=TableFilter)

    def to_mapping(self) -> dict[str, Any]:
        return {
            "items": list(self.items),
            "total": int(self.total),
            "page": int(self.page),
            "page_size": int(self.page_size),
            "has_more": bool(self.has_more),
            "sort": [descriptor.to_mapping() for descriptor in self.sort],
            "filter": self.filter.to_mapping(),
        }
