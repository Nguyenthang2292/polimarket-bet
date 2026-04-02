from unittest.mock import MagicMock

from src.config import settings
from src.gui.event_bus import AppEventBus
from src.gui.poller import BackgroundPoller


class _DummyOpenOrdersFetcher:
    def __init__(self, responses: list[object]) -> None:
        self._responses = list(responses)
        self.last_fetch_failed = False

    def fetch_open_orders(self):
        if not self._responses:
            self.last_fetch_failed = False
            return []
        response = self._responses.pop(0)
        if isinstance(response, Exception):
            self.last_fetch_failed = True
            raise response
        if response is None:
            self.last_fetch_failed = True
            return []
        self.last_fetch_failed = False
        return response


def test_poller_publishes_events(monkeypatch) -> None:
    monkeypatch.setattr(settings, "paper_mode", True)
    bus = AppEventBus()
    received: dict[str, list[dict]] = {"DATA_UPDATED": [], "AWS_STATUS": [], "PAPER_DATA_UPDATED": [], "PAPER_STATUS": [], "PAPER_LOG_LINE": []}
    for event_type in received:
        bus.subscribe(event_type, lambda payload, event_type=event_type: received[event_type].append(payload))

    dynamo = MagicMock()
    dynamo.get_open_positions.return_value = []
    dynamo.get_active_martingale_session.return_value = None
    dynamo.get_account_balance_allowance.return_value = {
        "account_balance": 1500.0,
        "account_allowance": 1500.0,
    }

    aws = MagicMock()
    aws.get_queue_depths.return_value = {"market_candidates": 3}
    aws.get_ecs_tasks.return_value = []
    aws.get_cloudwatch_metrics.return_value = {}

    repo = MagicMock()
    repo.is_storage_available.return_value = True
    repo.get_active_session.return_value = None
    repo.list_open_positions.return_value = []

    poller = BackgroundPoller(bus=bus, dynamo=dynamo, aws=aws, paper_repo=repo, paper_mode=True, interval=0.05)
    poller._poll()
    bus.drain()

    assert received["DATA_UPDATED"]
    assert received["AWS_STATUS"]
    assert received["PAPER_DATA_UPDATED"]
    assert any(item["scope"] == "scan" and item["state"] == "SCANNING" for item in received["PAPER_STATUS"])
    assert any(item["scope"] == "scan" and item["state"] == "IDLE" for item in received["PAPER_STATUS"])
    assert any(item["message"] == "paper snapshot refreshed" for item in received["PAPER_LOG_LINE"])


def test_poller_continues_after_error(monkeypatch) -> None:
    monkeypatch.setattr(settings, "paper_mode", True)
    bus = AppEventBus()
    aws_updates: list[dict] = []
    bus.subscribe("AWS_STATUS", lambda p: aws_updates.append(p))

    dynamo = MagicMock()
    dynamo.get_open_positions.side_effect = [Exception("boom"), [], []]
    dynamo.get_active_martingale_session.return_value = None
    dynamo.get_account_balance_allowance.return_value = None

    aws = MagicMock()
    aws.get_queue_depths.return_value = {}
    aws.get_ecs_tasks.return_value = []
    aws.get_cloudwatch_metrics.return_value = {}

    repo = MagicMock()
    repo.is_storage_available.return_value = False
    repo.get_active_session.return_value = None
    repo.list_open_positions.return_value = []

    statuses: list[dict] = []
    logs: list[dict] = []
    bus.subscribe("PAPER_STATUS", lambda payload: statuses.append(payload))
    bus.subscribe("PAPER_LOG_LINE", lambda payload: logs.append(payload))

    poller = BackgroundPoller(bus=bus, dynamo=dynamo, aws=aws, paper_repo=repo, paper_mode=True, interval=0.05)
    poller._poll()
    bus.drain()

    assert aws_updates
    assert any(item["state"] == "ERROR" and item["reason"] == "paper storage unavailable" for item in statuses)
    assert any(item["message"] == "paper storage unavailable" for item in logs)
    repo.get_active_session.assert_not_called()


def test_poller_includes_account_balance_in_data_updated(monkeypatch) -> None:
    monkeypatch.setattr(settings, "paper_mode", False)
    bus = AppEventBus()
    updates: list[dict] = []
    bus.subscribe("DATA_UPDATED", lambda payload: updates.append(payload))

    dynamo = MagicMock()
    dynamo.get_open_positions.return_value = []
    dynamo.get_active_martingale_session.return_value = None
    dynamo.get_account_balance_allowance.return_value = {
        "account_balance": 999.5,
        "account_allowance": 1000.0,
    }

    aws = MagicMock()
    aws.get_queue_depths.return_value = {}
    aws.get_ecs_tasks.return_value = []
    aws.get_cloudwatch_metrics.return_value = {}

    poller = BackgroundPoller(bus=bus, dynamo=dynamo, aws=aws, interval=0.05)
    poller._poll()
    bus.drain()

    assert updates
    assert updates[-1]["account_balance"] == {"account_balance": 999.5, "account_allowance": 1000.0}


def test_poller_includes_live_exposure_rows(monkeypatch) -> None:
    monkeypatch.setattr(settings, "paper_mode", False)
    bus = AppEventBus()
    updates: list[dict] = []
    bus.subscribe("DATA_UPDATED", lambda payload: updates.append(payload))

    dynamo = MagicMock()
    dynamo.get_open_positions.return_value = [
        {
            "market_id": "mkt-1",
            "side": "YES",
            "entry_price": 0.5,
            "size": 10.0,
            "opened_at": "2026-04-01T10:00:00Z",
        }
    ]
    dynamo.get_active_martingale_session.return_value = None
    dynamo.get_account_balance_allowance.return_value = None

    aws = MagicMock()
    aws.get_queue_depths.return_value = {}
    aws.get_ecs_tasks.return_value = []
    aws.get_cloudwatch_metrics.return_value = {}

    fetcher = _DummyOpenOrdersFetcher(
        responses=[
            [
                {
                    "id": "ord-1",
                    "question": "Will Team A win?",
                    "outcome": "YES",
                    "price": "0.52",
                    "original_size": "10",
                    "created_at": "2026-04-01T11:00:00Z",
                }
            ]
        ]
    )

    poller = BackgroundPoller(
        bus=bus,
        dynamo=dynamo,
        aws=aws,
        open_orders_fetcher=fetcher,
        interval=0.05,
    )
    poller._poll()
    bus.drain()

    assert updates
    rows = updates[-1]["live_exposure_rows"]
    assert rows[0]["row_type"] == "OPEN_ORDER"
    assert rows[1]["row_type"] == "OPEN_POSITION"
    assert updates[-1]["live_exposure_is_stale"] is False


def test_poller_keeps_snapshot_when_open_orders_fetch_fails(monkeypatch) -> None:
    monkeypatch.setattr(settings, "paper_mode", False)
    bus = AppEventBus()
    updates: list[dict] = []
    bus.subscribe("DATA_UPDATED", lambda payload: updates.append(payload))

    dynamo = MagicMock()
    dynamo.get_open_positions.return_value = []
    dynamo.get_active_martingale_session.return_value = None
    dynamo.get_account_balance_allowance.return_value = None

    aws = MagicMock()
    aws.get_queue_depths.return_value = {}
    aws.get_ecs_tasks.return_value = []
    aws.get_cloudwatch_metrics.return_value = {}

    fetcher = _DummyOpenOrdersFetcher(
        responses=[
            [
                {
                    "id": "ord-1",
                    "question": "Will Team A win?",
                    "outcome": "YES",
                    "price": "0.52",
                    "original_size": "10",
                    "created_at": "2026-04-01T11:00:00Z",
                }
            ],
            RuntimeError("gamma timeout"),
        ]
    )

    poller = BackgroundPoller(
        bus=bus,
        dynamo=dynamo,
        aws=aws,
        open_orders_fetcher=fetcher,
        interval=0.05,
    )
    poller._poll()
    poller._poll()
    bus.drain()

    assert len(updates) == 2
    assert updates[0]["live_exposure_is_stale"] is False
    assert updates[1]["live_exposure_is_stale"] is True
    assert updates[1]["live_exposure_rows"]
    assert updates[1]["live_exposure_last_error"] == "gamma timeout"


def test_poller_uses_dynamic_live_refresh_interval(monkeypatch) -> None:
    monkeypatch.setattr(settings, "paper_mode", False)
    monkeypatch.setattr(settings, "live_orders_refresh_sec", 9)

    poller = BackgroundPoller(
        bus=AppEventBus(),
        dynamo=MagicMock(),
        aws=MagicMock(),
        interval=0.05,
    )

    assert poller._current_interval() == 9
