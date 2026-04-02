from __future__ import annotations

from src.gui.models.live_exposure_view import LiveExposureView


def test_build_sorts_open_orders_before_open_positions() -> None:
    view = LiveExposureView()

    payload = view.build(
        open_orders=[
            {
                "id": "ord-1",
                "question": "Will Team A win?",
                "outcome": "YES",
                "price": "0.52",
                "original_size": "10",
                "created_at": "2026-04-01T10:00:00Z",
            }
        ],
        positions=[
            {
                "market_id": "mkt-2",
                "side": "NO",
                "entry_price": 0.48,
                "size": 12.0,
                "opened_at": "2026-04-01T09:00:00Z",
            }
        ],
    )

    rows = payload["rows"]
    assert payload["is_stale"] is False
    assert rows[0]["row_type"] == "OPEN_ORDER"
    assert rows[1]["row_type"] == "OPEN_POSITION"
    assert rows[0]["sort_priority"] < rows[1]["sort_priority"]


def test_build_keeps_snapshot_when_open_orders_fetch_fails() -> None:
    view = LiveExposureView()
    success_payload = view.build(
        open_orders=[
            {
                "id": "ord-1",
                "question": "Will Team A win?",
                "outcome": "YES",
                "price": "0.52",
                "original_size": "10",
                "created_at": "2026-04-01T10:00:00Z",
            }
        ],
        positions=[],
    )
    assert success_payload["rows"]

    stale_payload = view.build(open_orders=None, positions=[], error="gamma timeout")
    assert stale_payload["is_stale"] is True
    assert stale_payload["rows"] == [
        {
            **success_payload["rows"][0],
            "is_stale": True,
            "last_error": "gamma timeout",
            "last_success_at": success_payload["last_success_at"],
        }
    ]


def test_build_uses_positions_when_no_snapshot_available() -> None:
    view = LiveExposureView()

    payload = view.build(
        open_orders=None,
        positions=[
            {
                "market_id": "mkt-2",
                "side": "NO",
                "entry_price": 0.48,
                "size": 12.0,
                "opened_at": "2026-04-01T09:00:00Z",
            }
        ],
        error="open orders unavailable",
    )

    assert payload["is_stale"] is True
    assert len(payload["rows"]) == 1
    assert payload["rows"][0]["row_type"] == "OPEN_POSITION"
    assert payload["rows"][0]["last_error"] == "open orders unavailable"
