from __future__ import annotations

from src.gui.panels.wallet_copy_parts.wallet_copy_pagination import (
    apply_snapshot_to_state,
    clear_sort,
    jump_page,
    next_page,
    prev_page,
    set_sort_direction,
    set_page_size,
    set_preset,
    set_search,
    toggle_sort,
    total_pages,
)
from src.gui.panels.wallet_copy_parts.wallet_copy_table_models import WalletCopyTableState


def test_set_search_resets_page_when_changed() -> None:
    state = WalletCopyTableState(page=3, search="")

    changed = set_search(state, "  alpha  ")

    assert changed is True
    assert state.search == "alpha"
    assert state.page == 1


def test_set_preset_resets_page() -> None:
    state = WalletCopyTableState(page=4, preset="all")

    changed = set_preset(state, "tracked")

    assert changed is True
    assert state.preset == "tracked"
    assert state.page == 1


def test_set_page_size_clamps_and_resets_page() -> None:
    state = WalletCopyTableState(page=5, page_size=50)

    changed = set_page_size(state, 77)

    assert changed is True
    assert state.page_size == 100
    assert state.page == 1


def test_next_prev_and_jump_page_obey_bounds() -> None:
    state = WalletCopyTableState(page=1, page_size=25, total=60)

    assert total_pages(state.total, state.page_size) == 3
    assert prev_page(state) is False
    assert next_page(state) is True
    assert state.page == 2
    assert jump_page(state, 999) is True
    assert state.page == 3
    assert next_page(state) is False


def test_toggle_sort_cycles_desc_asc() -> None:
    state = WalletCopyTableState(page=2, sort=[])

    assert toggle_sort(state, "score") is True
    assert state.sort == [{"column": "score", "direction": "desc"}]
    assert state.page == 1

    assert toggle_sort(state, "score") is True
    assert state.sort == [{"column": "score", "direction": "asc"}]

    assert toggle_sort(state, "score") is True
    assert state.sort == [{"column": "score", "direction": "desc"}]


def test_toggle_sort_maintains_priority_order() -> None:
    state = WalletCopyTableState(sort=[{"column": "win_rate", "direction": "asc"}])

    assert toggle_sort(state, "score") is True
    assert state.sort == [
        {"column": "score", "direction": "desc"},
        {"column": "win_rate", "direction": "asc"},
    ]

    assert clear_sort(state) is True
    assert state.sort == []


def test_set_sort_direction_sets_desc_and_asc() -> None:
    state = WalletCopyTableState(page=4, sort=[{"column": "win_rate", "direction": "asc"}])

    assert set_sort_direction(state, "roi_30d", "desc") is True
    assert state.sort[0] == {"column": "roi_30d", "direction": "desc"}
    assert state.page == 1

    assert set_sort_direction(state, "roi_30d", "asc") is True
    assert state.sort[0] == {"column": "roi_30d", "direction": "asc"}

    assert set_sort_direction(state, "roi_30d", "asc") is False


def test_apply_snapshot_to_state_updates_and_clamps_page() -> None:
    state = WalletCopyTableState(page=8, page_size=25, total=0, sort=[])
    payload = {
        "total": 7,
        "page": 8,
        "page_size": 25,
        "has_more": False,
        "sort": [{"column": "score", "direction": "desc"}],
        "filter": {"search": "0xabc", "preset": "tracked"},
    }

    apply_snapshot_to_state(state, payload)

    assert state.total == 7
    assert state.page == 1
    assert state.page_size == 25
    assert state.has_more is False
    assert state.sort == [{"column": "score", "direction": "desc"}]
    assert state.search == "0xabc"
    assert state.preset == "tracked"
