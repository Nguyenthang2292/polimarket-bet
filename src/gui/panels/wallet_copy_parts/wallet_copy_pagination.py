from __future__ import annotations

from typing import Any

from src.btc_auto.wallet_copy.query_models import ALLOWED_PAGE_SIZES

from .wallet_copy_table_models import WalletCopyTableState


def clamp_page_size(value: Any, default: int = 50) -> int:
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        parsed = int(default)
    if parsed in ALLOWED_PAGE_SIZES:
        return parsed
    nearest = min(ALLOWED_PAGE_SIZES, key=lambda size: abs(size - parsed))
    return int(nearest)


def normalize_page(value: Any) -> int:
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        parsed = 1
    return max(1, parsed)


def total_pages(total: int, page_size: int) -> int:
    safe_total = max(int(total), 0)
    safe_size = max(int(page_size), 1)
    if safe_total <= 0:
        return 1
    return ((safe_total - 1) // safe_size) + 1


def clamp_page_for_total(page: int, total: int, page_size: int) -> int:
    return min(max(1, int(page)), total_pages(total, page_size))


def apply_snapshot_to_state(state: WalletCopyTableState, payload: dict[str, Any]) -> None:
    state.total = max(0, int(payload.get("total") or 0))
    state.page_size = clamp_page_size(payload.get("page_size"), default=state.page_size)
    state.page = clamp_page_for_total(payload.get("page") or state.page, state.total, state.page_size)
    state.has_more = bool(payload.get("has_more"))
    raw_sort = payload.get("sort")
    state.sort = list(raw_sort) if isinstance(raw_sort, list) else list(state.sort)
    raw_filter = payload.get("filter")
    if isinstance(raw_filter, dict):
        state.search = str(raw_filter.get("search") or state.search)
        state.preset = str(raw_filter.get("preset") or state.preset).lower()


def set_search(state: WalletCopyTableState, value: Any) -> bool:
    target = str(value or "").strip()
    if target == state.search:
        return False
    state.search = target
    state.page = 1
    return True


def set_preset(state: WalletCopyTableState, value: str) -> bool:
    target = str(value or "all").strip().lower() or "all"
    if target == state.preset:
        return False
    state.preset = target
    state.page = 1
    return True


def set_page_size(state: WalletCopyTableState, value: Any) -> bool:
    next_size = clamp_page_size(value, default=state.page_size)
    if next_size == state.page_size:
        return False
    state.page_size = next_size
    state.page = 1
    return True


def next_page(state: WalletCopyTableState) -> bool:
    max_page = total_pages(state.total, state.page_size)
    if state.page >= max_page:
        return False
    state.page += 1
    return True


def prev_page(state: WalletCopyTableState) -> bool:
    if state.page <= 1:
        return False
    state.page -= 1
    return True


def jump_page(state: WalletCopyTableState, page: Any) -> bool:
    target = clamp_page_for_total(normalize_page(page), state.total, state.page_size)
    if target == state.page:
        return False
    state.page = target
    return True


def toggle_sort(state: WalletCopyTableState, column: str) -> bool:
    normalized = str(column or "").strip()
    if not normalized:
        return False

    current = list(state.sort)
    index = next((i for i, item in enumerate(current) if str(item.get("column") or "") == normalized), None)
    if index is None:
        current.insert(0, {"column": normalized, "direction": "desc"})
    else:
        descriptor = dict(current[index])
        direction = str(descriptor.get("direction") or "asc").lower()
        if direction == "desc":
            descriptor["direction"] = "asc"
            current.pop(index)
            current.insert(0, descriptor)
        else:
            descriptor["direction"] = "desc"
            current.pop(index)
            current.insert(0, descriptor)

    if current == state.sort:
        return False
    state.sort = current
    state.page = 1
    return True


def set_sort_direction(state: WalletCopyTableState, column: str, direction: str) -> bool:
    normalized = str(column or "").strip()
    normalized_direction = str(direction or "").strip().lower()
    if not normalized or normalized_direction not in {"asc", "desc"}:
        return False

    current = list(state.sort)
    index = next((i for i, item in enumerate(current) if str(item.get("column") or "") == normalized), None)
    descriptor = {"column": normalized, "direction": normalized_direction}
    if index is None:
        current.insert(0, descriptor)
    else:
        existing = dict(current[index])
        if (
            str(existing.get("column") or "") == normalized
            and str(existing.get("direction") or "").lower() == normalized_direction
            and index == 0
        ):
            return False
        current.pop(index)
        current.insert(0, descriptor)

    if current == state.sort:
        return False
    state.sort = current
    state.page = 1
    return True


def clear_sort(state: WalletCopyTableState) -> bool:
    if not state.sort:
        return False
    state.sort = []
    state.page = 1
    return True
