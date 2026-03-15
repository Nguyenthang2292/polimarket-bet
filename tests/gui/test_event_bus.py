import threading

from src.gui.event_bus import AppEventBus


def test_subscribe_and_receive() -> None:
    bus = AppEventBus()
    received: list[dict[str, int]] = []
    bus.subscribe("DATA_UPDATED", lambda payload: received.append(payload))
    bus.publish("DATA_UPDATED", {"count": 5})
    bus.drain()
    assert received == [{"count": 5}]


def test_multiple_subscribers_same_event() -> None:
    bus = AppEventBus()
    a: list[str] = []
    b: list[str] = []
    bus.subscribe("LOG_LINE", lambda p: a.append(p))
    bus.subscribe("LOG_LINE", lambda p: b.append(p))
    bus.publish("LOG_LINE", "hello")
    bus.drain()
    assert a == ["hello"]
    assert b == ["hello"]


def test_publish_from_background_thread() -> None:
    bus = AppEventBus()
    received: list[dict[str, str]] = []
    bus.subscribe("AWS_STATUS", lambda p: received.append(p))

    def bg() -> None:
        bus.publish("AWS_STATUS", {"ecs": "RUNNING"})

    t = threading.Thread(target=bg)
    t.start()
    t.join()
    bus.drain()
    assert received == [{"ecs": "RUNNING"}]


def test_drain_only_processes_queued_events() -> None:
    bus = AppEventBus()
    received: list[int] = []
    bus.subscribe("DATA_UPDATED", lambda p: received.append(p))
    bus.publish("DATA_UPDATED", 1)
    bus.publish("DATA_UPDATED", 2)
    bus.drain()
    assert received == [1, 2]
    bus.drain()
    assert received == [1, 2]


def test_unknown_event_type_is_ignored() -> None:
    bus = AppEventBus()
    bus.publish("UNKNOWN_EVENT", {})
    bus.drain()