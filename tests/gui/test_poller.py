import time
from unittest.mock import MagicMock

from src.gui.event_bus import AppEventBus
from src.gui.poller import BackgroundPoller


def test_poller_publishes_events() -> None:
    bus = AppEventBus()
    received: list[dict] = []
    bus.subscribe("DATA_UPDATED", lambda p: received.append(p))
    bus.subscribe("AWS_STATUS", lambda p: received.append(p))

    dynamo = MagicMock()
    dynamo.get_open_positions.return_value = []
    dynamo.get_active_martingale_session.return_value = None

    aws = MagicMock()
    aws.get_queue_depths.return_value = {"market_candidates": 3}
    aws.get_ecs_tasks.return_value = []
    aws.get_cloudwatch_metrics.return_value = {}

    poller = BackgroundPoller(bus=bus, dynamo=dynamo, aws=aws, interval=0.05)
    poller.start()
    time.sleep(0.15)
    poller.stop()

    bus.drain()
    assert len(received) >= 2


def test_poller_continues_after_error() -> None:
    bus = AppEventBus()
    published: list[dict] = []
    bus.subscribe("DATA_UPDATED", lambda p: published.append(p))

    dynamo = MagicMock()
    dynamo.get_open_positions.side_effect = [Exception("boom"), [], []]
    dynamo.get_active_martingale_session.return_value = None

    aws = MagicMock()
    aws.get_queue_depths.return_value = {}
    aws.get_ecs_tasks.return_value = []
    aws.get_cloudwatch_metrics.return_value = {}

    poller = BackgroundPoller(bus=bus, dynamo=dynamo, aws=aws, interval=0.05)
    poller.start()
    time.sleep(0.2)
    poller.stop()

    bus.drain()
    assert len(published) >= 1