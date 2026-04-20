from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

import pytest

from src.btc_auto.wallet_copy.control_repository import (
    ControlStateRepository,
    WcopyControlState,
)


class _FakeTable:
    def __init__(self) -> None:
        self._item: dict[str, Any] | None = None

    def get_item(self, *, Key: dict[str, Any]) -> dict[str, Any]:
        _ = Key
        if self._item is None:
            return {}
        return {"Item": dict(self._item)}

    def put_item(self, *, Item: dict[str, Any]) -> None:
        self._item = dict(Item)


class _RaisingTable:
    def get_item(self, *, Key: dict[str, Any]) -> dict[str, Any]:
        _ = Key
        raise RuntimeError("boom-get")

    def put_item(self, *, Item: dict[str, Any]) -> None:
        _ = Item
        raise RuntimeError("boom-set")


def test_control_repository_get_returns_default_when_missing() -> None:
    repo = ControlStateRepository(table=_FakeTable())

    state = repo.get()

    assert state.mode == "balanced"
    assert state.paused is False
    assert isinstance(state.updated_at, datetime)


def test_control_repository_set_get_round_trip() -> None:
    table = _FakeTable()
    repo = ControlStateRepository(table=table)
    expected = WcopyControlState(
        mode="aggressive",
        paused=True,
        updated_at=datetime(2026, 4, 20, 3, 0, tzinfo=timezone.utc),
    )

    repo.set(expected)
    actual = repo.get()

    assert actual.mode == "aggressive"
    assert actual.paused is True
    assert actual.updated_at == expected.updated_at


def test_control_repository_get_malformed_data_falls_back_safe_values() -> None:
    table = _FakeTable()
    table._item = {
        "control_id": "wcopy",
        "mode": "INVALID-MODE",
        "paused": "nope",
        "updated_at": "not-a-date",
    }
    repo = ControlStateRepository(table=table)

    state = repo.get()

    assert state.mode == "balanced"
    assert state.paused is False
    assert isinstance(state.updated_at, datetime)


def test_control_repository_propagates_table_exceptions() -> None:
    repo = ControlStateRepository(table=_RaisingTable())

    with pytest.raises(RuntimeError, match="boom-get"):
        _ = repo.get()
    with pytest.raises(RuntimeError, match="boom-set"):
        repo.set(WcopyControlState.default())

