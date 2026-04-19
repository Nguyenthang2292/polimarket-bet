from __future__ import annotations

from src.btc_auto.wallet_copy.query_models import (
    ALLOWED_PAGE_SIZES,
    PageSnapshot,
    SortDescriptor,
    TableFilter,
    TableQuery,
    clamp_page,
    clamp_page_size,
)


def test_clamp_page_size_accepts_allowed_values() -> None:
    for value in ALLOWED_PAGE_SIZES:
        assert clamp_page_size(value) == value


def test_clamp_page_size_uses_nearest_allowed_value() -> None:
    assert clamp_page_size(24) == 25
    assert clamp_page_size(63) == 50
    assert clamp_page_size(99) == 100


def test_clamp_page_size_handles_invalid_input() -> None:
    assert clamp_page_size("abc", default=50) == 50
    assert clamp_page_size(None, default=100) == 100


def test_clamp_page_is_always_at_least_one() -> None:
    assert clamp_page(1) == 1
    assert clamp_page(0) == 1
    assert clamp_page(-5) == 1
    assert clamp_page("abc") == 1


def test_sort_descriptor_from_mapping_normalizes_direction() -> None:
    descriptor = SortDescriptor.from_mapping({"column": "score", "direction": "DESC"})
    assert descriptor is not None
    assert descriptor.column == "score"
    assert descriptor.direction == "desc"


def test_table_filter_from_mapping_keeps_extras() -> None:
    filter_state = TableFilter.from_mapping(
        {
            "search": "alpha",
            "preset": "tracked",
            "foo": "bar",
        }
    )
    assert filter_state.search == "alpha"
    assert filter_state.preset == "tracked"
    assert filter_state.extras == {"foo": "bar"}


def test_table_query_roundtrip_mapping() -> None:
    query = TableQuery.from_mapping(
        {
            "page": "2",
            "page_size": 49,
            "sort": [
                {"column": "score", "direction": "desc"},
                {"column": "address", "direction": "asc"},
            ],
            "filter": {"search": "0xabc", "preset": "tracked", "tag": "x"},
        }
    )
    payload = query.to_mapping()

    assert payload["page"] == 2
    assert payload["page_size"] == 50
    assert payload["sort"] == [
        {"column": "score", "direction": "desc"},
        {"column": "address", "direction": "asc"},
    ]
    assert payload["filter"] == {"search": "0xabc", "preset": "tracked", "tag": "x"}


def test_page_snapshot_to_mapping_includes_contract_fields() -> None:
    snapshot = PageSnapshot(
        items=[{"address": "0x1"}],
        total=1,
        page=1,
        page_size=50,
        has_more=False,
        sort=(SortDescriptor(column="score", direction="desc"),),
        filter=TableFilter(search="0x", preset="all"),
    )
    payload = snapshot.to_mapping()

    assert payload == {
        "items": [{"address": "0x1"}],
        "total": 1,
        "page": 1,
        "page_size": 50,
        "has_more": False,
        "sort": [{"column": "score", "direction": "desc"}],
        "filter": {"search": "0x", "preset": "all"},
    }
