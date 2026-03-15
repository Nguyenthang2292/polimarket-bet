# Local Dashboard UI Implementation Plan

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Build a Dear PyGui local developer dashboard with 5 panels (Control, AWS, Pipeline, Logs, Positions) using MVC + Event Bus architecture.

**Architecture:** Three decoupled layers â€” Model (DynamoReader, AWSReader, LogCapture, ControlProxy), EventBus (thread-safe pub/sub with manual drain loop), View (5 DPG panels behind a sidebar). Background thread polls AWS/DynamoDB every 2s and publishes events; main DPG render loop drains the queue each frame.

**Tech Stack:** Python 3.12, Dear PyGui â‰¥ 2.0, boto3, structlog, pytest + moto

---

## [DONE] Task 1: Add dependency and create module skeleton

**Files:**
- Modify: `pyproject.toml`
- Create: `src/gui/__init__.py`
- Create: `src/gui/models/__init__.py`
- Create: `src/gui/panels/__init__.py`

**Step 1: Add dearpygui to pyproject.toml**

In `pyproject.toml`, add after the existing `[project.optional-dependencies]` dev block:

```toml
gui = [
    "dearpygui>=2.0.0",
]
```

**Step 2: Install**

```bash
uv pip install -e ".[gui]"
```

Expected: installs dearpygui with no errors.

**Step 3: Create empty `__init__.py` files**

```bash
mkdir -p src/gui/models src/gui/panels
touch src/gui/__init__.py src/gui/models/__init__.py src/gui/panels/__init__.py
```

**Step 4: Verify import works**

```bash
uv run python -c "import dearpygui.dearpygui as dpg; print(dpg.__version__)"
```

Expected: prints a version string like `2.0.0`.

**Step 5: Commit**

```bash
git add pyproject.toml src/gui/
git commit -m "feat(gui): scaffold module structure and add dearpygui dependency"
```

---

## [DONE] Task 2: EventBus

The core of the architecture. Thread-safe publish/subscribe with a `drain()` method for the main thread render loop.

**Files:**
- Create: `src/gui/event_bus.py`
- Create: `tests/gui/test_event_bus.py`

**Step 1: Write failing tests**

Create `tests/gui/__init__.py` (empty), then `tests/gui/test_event_bus.py`:

```python
import threading
from src.gui.event_bus import AppEventBus


def test_subscribe_and_receive():
    bus = AppEventBus()
    received = []
    bus.subscribe("DATA_UPDATED", lambda payload: received.append(payload))
    bus.publish("DATA_UPDATED", {"count": 5})
    bus.drain()
    assert received == [{"count": 5}]


def test_multiple_subscribers_same_event():
    bus = AppEventBus()
    a, b = [], []
    bus.subscribe("LOG_LINE", lambda p: a.append(p))
    bus.subscribe("LOG_LINE", lambda p: b.append(p))
    bus.publish("LOG_LINE", "hello")
    bus.drain()
    assert a == ["hello"]
    assert b == ["hello"]


def test_publish_from_background_thread():
    bus = AppEventBus()
    received = []
    bus.subscribe("AWS_STATUS", lambda p: received.append(p))

    def bg():
        bus.publish("AWS_STATUS", {"ecs": "RUNNING"})

    t = threading.Thread(target=bg)
    t.start()
    t.join()
    bus.drain()
    assert received == [{"ecs": "RUNNING"}]


def test_drain_only_processes_queued_events():
    bus = AppEventBus()
    received = []
    bus.subscribe("DATA_UPDATED", lambda p: received.append(p))
    bus.publish("DATA_UPDATED", 1)
    bus.publish("DATA_UPDATED", 2)
    bus.drain()
    assert received == [1, 2]
    # drain again â€” nothing new
    bus.drain()
    assert received == [1, 2]


def test_unknown_event_type_is_ignored():
    bus = AppEventBus()
    bus.publish("UNKNOWN_EVENT", {})  # no subscribers
    bus.drain()  # must not raise
```

**Step 2: Run to verify failure**

```bash
uv run pytest tests/gui/test_event_bus.py -v
```

Expected: `ModuleNotFoundError: No module named 'src.gui.event_bus'`

**Step 3: Implement `src/gui/event_bus.py`**

```python
from __future__ import annotations

import queue
from collections import defaultdict
from typing import Any, Callable


class AppEventBus:
    def __init__(self) -> None:
        self._subscribers: dict[str, list[Callable]] = defaultdict(list)
        self._queue: queue.Queue[tuple[str, Any]] = queue.Queue()

    def subscribe(self, event_type: str, callback: Callable[[Any], None]) -> None:
        self._subscribers[event_type].append(callback)

    def publish(self, event_type: str, payload: Any = None) -> None:
        """Safe to call from any thread."""
        self._queue.put((event_type, payload))

    def drain(self) -> None:
        """Call from main thread only â€” processes all queued events."""
        while True:
            try:
                event_type, payload = self._queue.get_nowait()
            except queue.Empty:
                break
            for callback in self._subscribers.get(event_type, []):
                callback(payload)
```

**Step 4: Run tests**

```bash
uv run pytest tests/gui/test_event_bus.py -v
```

Expected: 5 tests PASS.

**Step 5: Commit**

```bash
git add src/gui/event_bus.py tests/gui/
git commit -m "feat(gui): add thread-safe AppEventBus with drain loop"
```

---

## [DONE] Task 3: ControlProxy

Wraps `KillSwitch`, `CircuitBreaker`, and in-memory `Settings` mutations. All side-effectful actions go through here.

**Files:**
- Create: `src/gui/models/control_proxy.py`
- Create: `tests/gui/test_control_proxy.py`

**Step 1: Write failing tests**

```python
from unittest.mock import MagicMock, patch
from src.gui.models.control_proxy import ControlProxy
from src.control.circuit_breaker import CircuitState


def test_activate_kill_switch():
    ks = MagicMock()
    proxy = ControlProxy(kill_switch=ks)
    proxy.activate_kill_switch()
    ks.activate.assert_called_once()


def test_kill_switch_status_active():
    ks = MagicMock()
    ks.is_active.return_value = True
    proxy = ControlProxy(kill_switch=ks)
    assert proxy.kill_switch_active() is True


def test_circuit_breaker_state():
    cb = MagicMock()
    cb.state = CircuitState.CLOSED
    cb.failure_threshold = 5
    cb._failures = 2
    proxy = ControlProxy(circuit_breaker=cb)
    state = proxy.circuit_breaker_state()
    assert state["state"] == "CLOSED"
    assert state["failures"] == 2
    assert state["threshold"] == 5


def test_reset_circuit_breaker():
    cb = MagicMock()
    proxy = ControlProxy(circuit_breaker=cb)
    proxy.reset_circuit_breaker()
    cb.record_success.assert_called_once()


def test_set_risk_profile():
    proxy = ControlProxy()
    with patch("src.gui.models.control_proxy.settings") as mock_settings:
        proxy.set_risk_profile("LIGHT")
        assert mock_settings.risk_profile == "LIGHT"


def test_set_dry_run():
    proxy = ControlProxy()
    with patch("src.gui.models.control_proxy.settings") as mock_settings:
        proxy.set_dry_run(False)
        assert mock_settings.dry_run is False


def test_set_martingale_enabled():
    proxy = ControlProxy()
    with patch("src.gui.models.control_proxy.settings") as mock_settings:
        proxy.set_martingale_enabled(True)
        assert mock_settings.martingale_enabled is True


def test_set_martingale_strategy():
    proxy = ControlProxy()
    with patch("src.gui.models.control_proxy.settings") as mock_settings:
        proxy.set_martingale_strategy("FIBONACCI")
        assert mock_settings.martingale_strategy == "FIBONACCI"
```

**Step 2: Run to verify failure**

```bash
uv run pytest tests/gui/test_control_proxy.py -v
```

Expected: `ModuleNotFoundError`

**Step 3: Implement `src/gui/models/control_proxy.py`**

```python
from __future__ import annotations

from typing import Any

from src.config import settings
from src.control.circuit_breaker import CircuitBreaker
from src.control.kill_switch import KillSwitch


class ControlProxy:
    def __init__(
        self,
        kill_switch: KillSwitch | None = None,
        circuit_breaker: CircuitBreaker | None = None,
    ) -> None:
        self._ks = kill_switch or KillSwitch()
        self._cb = circuit_breaker or CircuitBreaker()

    def activate_kill_switch(self) -> None:
        self._ks.activate()

    def kill_switch_active(self) -> bool:
        return self._ks.is_active()

    def circuit_breaker_state(self) -> dict[str, Any]:
        return {
            "state": self._cb.state.value,
            "failures": self._cb._failures,
            "threshold": self._cb.failure_threshold,
        }

    def reset_circuit_breaker(self) -> None:
        self._cb.record_success()

    def set_risk_profile(self, value: str) -> None:
        settings.risk_profile = value  # type: ignore[assignment]

    def set_dry_run(self, value: bool) -> None:
        settings.dry_run = value

    def set_martingale_enabled(self, value: bool) -> None:
        settings.martingale_enabled = value

    def set_martingale_strategy(self, value: str) -> None:
        settings.martingale_strategy = value
```

**Step 4: Run tests**

```bash
uv run pytest tests/gui/test_control_proxy.py -v
```

Expected: 8 tests PASS.

**Step 5: Commit**

```bash
git add src/gui/models/control_proxy.py tests/gui/test_control_proxy.py
git commit -m "feat(gui): add ControlProxy wrapping KillSwitch, CircuitBreaker, Settings"
```

---

## [DONE] Task 4: DynamoReader

Reads positions and martingale sessions from DynamoDB. Uses moto for tests.

**Files:**
- Create: `src/gui/models/dynamo_reader.py`
- Create: `tests/gui/test_dynamo_reader.py`

**Step 1: Write failing tests**

```python
import boto3
import pytest
from moto import mock_aws
from src.gui.models.dynamo_reader import DynamoReader


TABLE_PREFIX = "test-bot"


def _create_table(dynamodb, name: str) -> None:
    dynamodb.create_table(
        TableName=name,
        KeySchema=[
            {"AttributeName": "pk", "KeyType": "HASH"},
            {"AttributeName": "sk", "KeyType": "RANGE"},
        ],
        AttributeDefinitions=[
            {"AttributeName": "pk", "AttributeType": "S"},
            {"AttributeName": "sk", "AttributeType": "S"},
        ],
        BillingMode="PAY_PER_REQUEST",
    )


@mock_aws
def test_get_open_positions_empty():
    dynamodb = boto3.resource("dynamodb", region_name="ap-southeast-1")
    _create_table(dynamodb, f"{TABLE_PREFIX}-positions")
    reader = DynamoReader(table_prefix=TABLE_PREFIX, region="ap-southeast-1")
    assert reader.get_open_positions() == []


@mock_aws
def test_get_open_positions_returns_open_only():
    dynamodb = boto3.resource("dynamodb", region_name="ap-southeast-1")
    _create_table(dynamodb, f"{TABLE_PREFIX}-positions")
    table = dynamodb.Table(f"{TABLE_PREFIX}-positions")
    table.put_item(Item={"pk": "POS#1", "sk": "POS", "state": "OPEN", "market_id": "MKT-1", "pnl_unrealized": "1.5"})
    table.put_item(Item={"pk": "POS#2", "sk": "POS", "state": "CLOSED", "market_id": "MKT-2", "pnl_unrealized": "-2.0"})
    reader = DynamoReader(table_prefix=TABLE_PREFIX, region="ap-southeast-1")
    positions = reader.get_open_positions()
    assert len(positions) == 1
    assert positions[0]["market_id"] == "MKT-1"


@mock_aws
def test_get_active_martingale_session_none():
    dynamodb = boto3.resource("dynamodb", region_name="ap-southeast-1")
    _create_table(dynamodb, f"{TABLE_PREFIX}-martingale_sessions")
    reader = DynamoReader(table_prefix=TABLE_PREFIX, region="ap-southeast-1")
    assert reader.get_active_martingale_session() is None


@mock_aws
def test_get_active_martingale_session_returns_active():
    dynamodb = boto3.resource("dynamodb", region_name="ap-southeast-1")
    _create_table(dynamodb, f"{TABLE_PREFIX}-martingale_sessions")
    table = dynamodb.Table(f"{TABLE_PREFIX}-martingale_sessions")
    table.put_item(Item={"pk": "SESSION#1", "sk": "SESSION", "status": "ACTIVE", "step": 2, "max_steps": 5})
    table.put_item(Item={"pk": "SESSION#2", "sk": "SESSION", "status": "COMPLETED", "step": 5, "max_steps": 5})
    reader = DynamoReader(table_prefix=TABLE_PREFIX, region="ap-southeast-1")
    session = reader.get_active_martingale_session()
    assert session is not None
    assert session["step"] == 2
```

**Step 2: Run to verify failure**

```bash
uv run pytest tests/gui/test_dynamo_reader.py -v
```

**Step 3: Implement `src/gui/models/dynamo_reader.py`**

```python
from __future__ import annotations

from typing import Any

import boto3
from boto3.dynamodb.conditions import Attr


class DynamoReader:
    def __init__(self, table_prefix: str, region: str = "ap-southeast-1") -> None:
        self._prefix = table_prefix
        self._db = boto3.resource("dynamodb", region_name=region)

    def _table(self, name: str):
        return self._db.Table(f"{self._prefix}-{name}")

    def get_open_positions(self) -> list[dict[str, Any]]:
        try:
            resp = self._table("positions").scan(
                FilterExpression=Attr("state").eq("OPEN")
            )
            return resp.get("Items", [])
        except Exception:
            return []

    def get_active_martingale_session(self) -> dict[str, Any] | None:
        try:
            resp = self._table("martingale_sessions").scan(
                FilterExpression=Attr("status").eq("ACTIVE")
            )
            items = resp.get("Items", [])
            return items[0] if items else None
        except Exception:
            return None
```

**Step 4: Run tests**

```bash
uv run pytest tests/gui/test_dynamo_reader.py -v
```

Expected: 4 tests PASS.

**Step 5: Commit**

```bash
git add src/gui/models/dynamo_reader.py tests/gui/test_dynamo_reader.py
git commit -m "feat(gui): add DynamoReader for positions and martingale sessions"
```

---

## [DONE] Task 5: AWSReader

Reads SQS queue depths, ECS task statuses, and CloudWatch metric values.

**Files:**
- Create: `src/gui/models/aws_reader.py`
- Create: `tests/gui/test_aws_reader.py`

**Step 1: Write failing tests**

```python
from unittest.mock import MagicMock, patch
from src.gui.models.aws_reader import AWSReader


def _make_reader(sqs=None, ecs=None, cw=None):
    reader = AWSReader(
        queue_urls={
            "market_candidates": "https://sqs.test/q1",
            "enriched_signals": "https://sqs.test/q2",
            "trade_decisions": "https://sqs.test/q3",
            "execution_results": "https://sqs.test/q4",
        },
        ecs_cluster="test-cluster",
    )
    if sqs:
        reader._sqs = sqs
    if ecs:
        reader._ecs = ecs
    if cw:
        reader._cw = cw
    return reader


def test_get_queue_depths():
    sqs = MagicMock()
    sqs.get_queue_attributes.return_value = {
        "Attributes": {"ApproximateNumberOfMessages": "7"}
    }
    reader = _make_reader(sqs=sqs)
    depths = reader.get_queue_depths()
    assert depths["market_candidates"] == 7
    assert len(depths) == 4


def test_get_queue_depths_handles_error():
    sqs = MagicMock()
    sqs.get_queue_attributes.side_effect = Exception("no creds")
    reader = _make_reader(sqs=sqs)
    depths = reader.get_queue_depths()
    assert all(v == -1 for v in depths.values())


def test_get_ecs_tasks():
    ecs = MagicMock()
    ecs.list_tasks.return_value = {"taskArns": ["arn:1", "arn:2"]}
    ecs.describe_tasks.return_value = {
        "tasks": [
            {"taskArn": "arn:1", "group": "service:ingestion-worker", "lastStatus": "RUNNING"},
            {"taskArn": "arn:2", "group": "service:enrichment-worker", "lastStatus": "PENDING"},
        ]
    }
    reader = _make_reader(ecs=ecs)
    tasks = reader.get_ecs_tasks()
    assert len(tasks) == 2
    assert tasks[0]["name"] == "ingestion-worker"
    assert tasks[0]["status"] == "RUNNING"


def test_get_ecs_tasks_handles_error():
    ecs = MagicMock()
    ecs.list_tasks.side_effect = Exception("no creds")
    reader = _make_reader(ecs=ecs)
    assert reader.get_ecs_tasks() == []


def test_get_cloudwatch_metrics():
    cw = MagicMock()
    cw.get_metric_statistics.return_value = {
        "Datapoints": [{"Sum": 42.0, "Timestamp": "2026-03-15T00:00:00Z"}]
    }
    reader = _make_reader(cw=cw)
    metrics = reader.get_cloudwatch_metrics()
    assert metrics["DecisionCount"] == 42.0


def test_get_cloudwatch_metrics_no_datapoints():
    cw = MagicMock()
    cw.get_metric_statistics.return_value = {"Datapoints": []}
    reader = _make_reader(cw=cw)
    metrics = reader.get_cloudwatch_metrics()
    assert metrics["DecisionCount"] is None
```

**Step 2: Run to verify failure**

```bash
uv run pytest tests/gui/test_aws_reader.py -v
```

**Step 3: Implement `src/gui/models/aws_reader.py`**

```python
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

import boto3


METRIC_NAMES = ["DecisionCount", "GrokError", "OrderFill", "DailyPnL"]


class AWSReader:
    def __init__(
        self,
        queue_urls: dict[str, str],
        ecs_cluster: str = "",
        region: str = "ap-southeast-1",
    ) -> None:
        self._queue_urls = queue_urls
        self._cluster = ecs_cluster
        self._sqs = boto3.client("sqs", region_name=region)
        self._ecs = boto3.client("ecs", region_name=region)
        self._cw = boto3.client("cloudwatch", region_name=region)

    def get_queue_depths(self) -> dict[str, int]:
        result: dict[str, int] = {}
        for name, url in self._queue_urls.items():
            try:
                resp = self._sqs.get_queue_attributes(
                    QueueUrl=url,
                    AttributeNames=["ApproximateNumberOfMessages"],
                )
                result[name] = int(resp["Attributes"]["ApproximateNumberOfMessages"])
            except Exception:
                result[name] = -1
        return result

    def get_ecs_tasks(self) -> list[dict[str, str]]:
        try:
            arns = self._ecs.list_tasks(cluster=self._cluster).get("taskArns", [])
            if not arns:
                return []
            tasks = self._ecs.describe_tasks(cluster=self._cluster, tasks=arns).get("tasks", [])
            return [
                {
                    "name": t.get("group", "unknown").split(":")[-1],
                    "status": t.get("lastStatus", "UNKNOWN"),
                }
                for t in tasks
            ]
        except Exception:
            return []

    def get_cloudwatch_metrics(self) -> dict[str, float | None]:
        result: dict[str, float | None] = {}
        now = datetime.now(timezone.utc)
        for metric in METRIC_NAMES:
            try:
                resp = self._cw.get_metric_statistics(
                    Namespace="PolymarketBot",
                    MetricName=metric,
                    StartTime=now - timedelta(hours=1),
                    EndTime=now,
                    Period=3600,
                    Statistics=["Sum"],
                )
                points = resp.get("Datapoints", [])
                result[metric] = points[0]["Sum"] if points else None
            except Exception:
                result[metric] = None
        return result
```

**Step 4: Run tests**

```bash
uv run pytest tests/gui/test_aws_reader.py -v
```

Expected: 6 tests PASS.

**Step 5: Commit**

```bash
git add src/gui/models/aws_reader.py tests/gui/test_aws_reader.py
git commit -m "feat(gui): add AWSReader for SQS depths, ECS tasks, CloudWatch metrics"
```

---

## [DONE] Task 6: LogCapture

Intercepts structlog output by injecting a custom processor into the chain.

**Files:**
- Create: `src/gui/models/log_capture.py`
- Create: `tests/gui/test_log_capture.py`

**Step 1: Write failing tests**

```python
import structlog
from src.gui.models.log_capture import LogCapture


def test_capture_receives_log_lines():
    capture = LogCapture()
    capture.install()

    logger = structlog.get_logger("test.module")
    logger.info("hello", key="value")

    lines = capture.drain()
    assert len(lines) == 1
    assert "hello" in lines[0]["message"]
    assert lines[0]["level"] == "info"
    assert lines[0]["logger"] == "test.module"

    capture.uninstall()


def test_drain_clears_buffer():
    capture = LogCapture()
    capture.install()
    structlog.get_logger("x").warning("msg")
    capture.drain()
    assert capture.drain() == []
    capture.uninstall()


def test_buffer_capped_at_500():
    capture = LogCapture()
    capture.install()
    logger = structlog.get_logger("x")
    for i in range(600):
        logger.info("line", i=i)
    lines = capture.drain()
    assert len(lines) <= 500
    capture.uninstall()
```

**Step 2: Run to verify failure**

```bash
uv run pytest tests/gui/test_log_capture.py -v
```

**Step 3: Implement `src/gui/models/log_capture.py`**

```python
from __future__ import annotations

import queue
from collections import deque
from typing import Any

import structlog

_MAX_LINES = 500


class LogCapture:
    def __init__(self) -> None:
        self._buffer: deque[dict[str, Any]] = deque(maxlen=_MAX_LINES)
        self._original_processors: list | None = None

    def _processor(self, logger: Any, method: str, event_dict: dict) -> dict:
        self._buffer.append({
            "level": method,
            "logger": event_dict.get("_record", {}).get("name", "") if hasattr(event_dict.get("_record", None), "name") else str(logger),
            "message": event_dict.get("event", ""),
            "data": {k: v for k, v in event_dict.items() if k not in ("event", "_record")},
        })
        return event_dict

    def install(self) -> None:
        current = structlog.get_config().get("processors", [])
        self._original_processors = list(current)
        structlog.configure(processors=[self._processor] + list(current))

    def uninstall(self) -> None:
        if self._original_processors is not None:
            structlog.configure(processors=self._original_processors)

    def drain(self) -> list[dict[str, Any]]:
        lines = list(self._buffer)
        self._buffer.clear()
        return lines
```

**Step 4: Run tests**

```bash
uv run pytest tests/gui/test_log_capture.py -v
```

Expected: 3 tests PASS.

**Step 5: Commit**

```bash
git add src/gui/models/log_capture.py tests/gui/test_log_capture.py
git commit -m "feat(gui): add LogCapture structlog processor interceptor"
```

---

## [DONE] Task 7: BackgroundPoller

Daemon thread that calls DynamoReader + AWSReader every 2s and publishes events.

**Files:**
- Create: `src/gui/poller.py`
- Create: `tests/gui/test_poller.py`

**Step 1: Write failing tests**

```python
import time
from unittest.mock import MagicMock
from src.gui.poller import BackgroundPoller
from src.gui.event_bus import AppEventBus


def test_poller_publishes_events():
    bus = AppEventBus()
    received = []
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
    assert len(received) >= 2  # at least one DATA_UPDATED + one AWS_STATUS


def test_poller_continues_after_error():
    bus = AppEventBus()
    published = []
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
    # Should have recovered and published after the first error
    assert len(published) >= 1
```

**Step 2: Run to verify failure**

```bash
uv run pytest tests/gui/test_poller.py -v
```

**Step 3: Implement `src/gui/poller.py`**

```python
from __future__ import annotations

import threading
import time
from typing import Any

import structlog

from src.gui.event_bus import AppEventBus
from src.gui.models.aws_reader import AWSReader
from src.gui.models.dynamo_reader import DynamoReader

logger = structlog.get_logger()


class BackgroundPoller:
    def __init__(
        self,
        bus: AppEventBus,
        dynamo: DynamoReader,
        aws: AWSReader,
        interval: float = 2.0,
    ) -> None:
        self._bus = bus
        self._dynamo = dynamo
        self._aws = aws
        self._interval = interval
        self._stop_event = threading.Event()
        self._thread = threading.Thread(target=self._loop, daemon=True)

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        self._thread.join(timeout=5)

    def _loop(self) -> None:
        while not self._stop_event.is_set():
            self._poll()
            self._stop_event.wait(self._interval)

    def _poll(self) -> None:
        try:
            positions = self._dynamo.get_open_positions()
            session = self._dynamo.get_active_martingale_session()
            self._bus.publish("DATA_UPDATED", {"positions": positions, "martingale_session": session})
        except Exception as exc:
            logger.warning("poller.dynamo_error", error=str(exc))

        try:
            depths = self._aws.get_queue_depths()
            tasks = self._aws.get_ecs_tasks()
            metrics = self._aws.get_cloudwatch_metrics()
            self._bus.publish("AWS_STATUS", {"depths": depths, "tasks": tasks, "metrics": metrics})
        except Exception as exc:
            logger.warning("poller.aws_error", error=str(exc))
```

**Step 4: Run tests**

```bash
uv run pytest tests/gui/test_poller.py -v
```

Expected: 2 tests PASS.

**Step 5: Commit**

```bash
git add src/gui/poller.py tests/gui/test_poller.py
git commit -m "feat(gui): add BackgroundPoller daemon thread with error recovery"
```

---

## [DONE] Task 8: App skeleton + Sidebar

DPG viewport, sidebar with 5 icons, manual render loop, panel switching. No tests (DPG rendering is verified manually).

**Files:**
- Create: `src/gui/app.py`
- Create: `src/gui/__main__.py`

**Step 1: Implement `src/gui/app.py`**

```python
from __future__ import annotations

import dearpygui.dearpygui as dpg

from src.gui.event_bus import AppEventBus

PANELS = ["control", "aws", "pipeline", "logs", "positions"]
PANEL_LABELS = {"control": "âš™", "aws": "â˜", "pipeline": "â–¶", "logs": "â‰¡", "positions": "ðŸ“Š"}
PANEL_COLORS = {
    "control": (247, 37, 133),
    "aws": (76, 201, 240),
    "pipeline": (123, 237, 159),
    "logs": (255, 214, 10),
    "positions": (181, 228, 140),
}
SIDEBAR_WIDTH = 60
PANEL_REGISTRY: dict[str, "BasePanel"] = {}


class App:
    def __init__(self, bus: AppEventBus) -> None:
        self._bus = bus
        self._active_panel = "control"

    def build(self) -> None:
        dpg.create_context()
        dpg.create_viewport(title="Polymarket Bot Dashboard", width=1100, height=700)
        dpg.setup_dearpygui()

        with dpg.window(tag="main_window", no_title_bar=True, no_resize=True, no_move=True):
            with dpg.group(horizontal=True):
                self._build_sidebar()
                with dpg.group(tag="panel_container"):
                    for name in PANELS:
                        panel = PANEL_REGISTRY.get(name)
                        if panel:
                            panel.build(visible=(name == self._active_panel))

        dpg.set_primary_window("main_window", True)

    def _build_sidebar(self) -> None:
        with dpg.child_window(width=SIDEBAR_WIDTH, tag="sidebar", border=False):
            dpg.add_spacer(height=8)
            dpg.add_text("BOT", color=(100, 100, 100))
            dpg.add_spacer(height=8)
            for name in PANELS:
                label = PANEL_LABELS[name]
                color = PANEL_COLORS[name]
                dpg.add_button(
                    label=label,
                    tag=f"sidebar_btn_{name}",
                    width=44,
                    height=44,
                    callback=lambda s, a, u=name: self._switch_panel(u),
                )
            dpg.add_spacer(height=8)

    def _switch_panel(self, name: str) -> None:
        if self._active_panel == name:
            return
        panel = PANEL_REGISTRY.get(self._active_panel)
        if panel:
            panel.hide()
        self._active_panel = name
        panel = PANEL_REGISTRY.get(name)
        if panel:
            panel.show()

    def run(self) -> None:
        self.build()
        dpg.show_viewport()
        while dpg.is_dearpygui_running():
            self._bus.drain()
            dpg.render_dearpygui_frame()
        dpg.destroy_context()
```

**Step 2: Implement `src/gui/__main__.py`**

```python
import os
from src.gui.event_bus import AppEventBus
from src.gui.app import App, PANEL_REGISTRY
from src.gui.poller import BackgroundPoller

MOCK_MODE = os.getenv("POLYMARKET_GUI_MOCK", "0") == "1"


def _build_models(bus: AppEventBus):
    from src.config import settings
    if MOCK_MODE:
        from src.gui.models.dynamo_reader import DynamoReader
        from src.gui.models.aws_reader import AWSReader
        from src.gui.models.control_proxy import ControlProxy
        from src.gui.models.log_capture import LogCapture
        # Mock implementations use same classes but with empty/fake data
        dynamo = DynamoReader(table_prefix="mock", region=settings.aws_region)
        aws = AWSReader(queue_urls={
            "market_candidates": "", "enriched_signals": "",
            "trade_decisions": "", "execution_results": "",
        })
    else:
        from src.gui.models.dynamo_reader import DynamoReader
        from src.gui.models.aws_reader import AWSReader
        dynamo = DynamoReader(
            table_prefix=settings.dynamodb_table_prefix,
            region=settings.aws_region,
        )
        aws = AWSReader(
            queue_urls={
                "market_candidates": settings.sqs_market_candidates_url,
                "enriched_signals": settings.sqs_enriched_signals_url,
                "trade_decisions": settings.sqs_trade_decisions_url,
                "execution_results": settings.sqs_execution_results_url,
            },
        )
    return dynamo, aws


def main() -> None:
    bus = AppEventBus()
    dynamo, aws = _build_models(bus)

    from src.gui.models.log_capture import LogCapture
    log_capture = LogCapture()
    log_capture.install()

    poller = BackgroundPoller(bus=bus, dynamo=dynamo, aws=aws)

    # Register panels (imported here to avoid circular imports)
    from src.gui.panels import control, aws as aws_panel, pipeline, logs, positions
    from src.gui.models.control_proxy import ControlProxy
    ctrl_proxy = ControlProxy()

    PANEL_REGISTRY["control"] = control.ControlPanel(bus=bus, proxy=ctrl_proxy)
    PANEL_REGISTRY["aws"] = aws_panel.AWSPanel(bus=bus)
    PANEL_REGISTRY["pipeline"] = pipeline.PipelinePanel(bus=bus)
    PANEL_REGISTRY["logs"] = logs.LogPanel(bus=bus, capture=log_capture)
    PANEL_REGISTRY["positions"] = positions.PositionsPanel(bus=bus)

    poller.start()
    app = App(bus=bus)
    app.run()
    poller.stop()
    log_capture.uninstall()


if __name__ == "__main__":
    main()
```

**Step 3: Verify it launches (will open empty window)**

```bash
uv run python -m src.gui
```

Expected: A window titled "Polymarket Bot Dashboard" opens. Close it manually.

**Step 4: Commit**

```bash
git add src/gui/app.py src/gui/__main__.py
git commit -m "feat(gui): add App skeleton with sidebar and manual render loop"
```

---

## [DONE] Task 9: BasePanel + ControlPanel

Define the `BasePanel` interface, then implement the Control panel with all widgets.

**Files:**
- Create: `src/gui/panels/base.py`
- Create: `src/gui/panels/control.py`

**Step 1: Implement `src/gui/panels/base.py`**

```python
from __future__ import annotations
from abc import ABC, abstractmethod
import dearpygui.dearpygui as dpg
from src.gui.event_bus import AppEventBus


class BasePanel(ABC):
    def __init__(self, bus: AppEventBus, tag: str) -> None:
        self._bus = bus
        self._tag = tag

    @abstractmethod
    def build(self, visible: bool = True) -> None: ...

    def show(self) -> None:
        dpg.configure_item(self._tag, show=True)

    def hide(self) -> None:
        dpg.configure_item(self._tag, show=False)
```

**Step 2: Implement `src/gui/panels/control.py`**

```python
from __future__ import annotations

import dearpygui.dearpygui as dpg

from src.gui.event_bus import AppEventBus
from src.gui.models.control_proxy import ControlProxy
from src.gui.panels.base import BasePanel

STRATEGIES = ["CLASSIC", "ANTI", "FIBONACCI", "D'ALEMBERT", "PAROLI", "OSCAR'S GRIND", "LABOUCHERE", "AUTO"]
RISK_PROFILES = ["LIGHT", "BALANCED", "AGGRESSIVE"]


class ControlPanel(BasePanel):
    def __init__(self, bus: AppEventBus, proxy: ControlProxy) -> None:
        super().__init__(bus, tag="panel_control")
        self._proxy = proxy

    def build(self, visible: bool = True) -> None:
        with dpg.child_window(tag=self._tag, show=visible, border=False):
            dpg.add_text("âš™ CONTROL PANEL", color=(247, 37, 133))
            dpg.add_separator()
            dpg.add_spacer(height=8)

            # Kill Switch
            with dpg.group(horizontal=True):
                dpg.add_button(
                    label="ðŸ”´ ACTIVATE KILL SWITCH",
                    callback=self._on_kill_switch,
                    width=200,
                )
                dpg.add_text("", tag="ks_status_text")
            self._bus.subscribe("DATA_UPDATED", self._refresh_kill_switch)

            dpg.add_spacer(height=12)

            # Circuit Breaker
            dpg.add_text("Circuit Breaker", color=(255, 214, 10))
            dpg.add_text("", tag="cb_state_text")
            dpg.add_progress_bar(tag="cb_progress", default_value=0.0, width=300)
            dpg.add_button(label="â†º Reset Circuit Breaker", callback=self._on_cb_reset)
            self._bus.subscribe("DATA_UPDATED", self._refresh_circuit_breaker)

            dpg.add_spacer(height=12)

            # Risk Profile
            dpg.add_text("Risk Profile", color=(76, 201, 240))
            with dpg.group(horizontal=True):
                for rp in RISK_PROFILES:
                    dpg.add_button(
                        label=rp,
                        tag=f"rp_btn_{rp}",
                        callback=lambda s, a, u=rp: self._on_risk_profile(u),
                        width=100,
                    )

            dpg.add_spacer(height=12)

            # Toggles
            dpg.add_checkbox(label="Dry Run", tag="dry_run_toggle",
                             callback=lambda s, a: self._proxy.set_dry_run(a))
            dpg.add_checkbox(label="Martingale Enabled", tag="martingale_toggle",
                             callback=lambda s, a: self._proxy.set_martingale_enabled(a))

            dpg.add_spacer(height=12)

            # Martingale Strategy
            dpg.add_text("Martingale Strategy", color=(76, 201, 240))
            dpg.add_combo(
                items=STRATEGIES,
                tag="strategy_combo",
                default_value="CLASSIC",
                callback=lambda s, a: self._proxy.set_martingale_strategy(a),
                width=200,
            )

    def _on_kill_switch(self) -> None:
        with dpg.window(label="Confirm", modal=True, tag="ks_confirm_modal",
                        width=350, height=100, pos=[375, 300]):
            dpg.add_text("Activate kill switch?\nThis halts trading in this process only.")
            with dpg.group(horizontal=True):
                dpg.add_button(label="Yes", width=75,
                               callback=lambda: self._confirm_kill_switch())
                dpg.add_button(label="Cancel", width=75,
                               callback=lambda: dpg.delete_item("ks_confirm_modal"))

    def _confirm_kill_switch(self) -> None:
        dpg.delete_item("ks_confirm_modal")
        self._proxy.activate_kill_switch()

    def _on_cb_reset(self) -> None:
        with dpg.window(label="Confirm", modal=True, tag="cb_confirm_modal",
                        width=300, height=80, pos=[400, 300]):
            dpg.add_text("Reset circuit breaker?")
            with dpg.group(horizontal=True):
                dpg.add_button(label="Yes", width=75,
                               callback=lambda: self._confirm_cb_reset())
                dpg.add_button(label="Cancel", width=75,
                               callback=lambda: dpg.delete_item("cb_confirm_modal"))

    def _confirm_cb_reset(self) -> None:
        dpg.delete_item("cb_confirm_modal")
        self._proxy.reset_circuit_breaker()

    def _on_risk_profile(self, profile: str) -> None:
        self._proxy.set_risk_profile(profile)

    def _refresh_kill_switch(self, _payload) -> None:
        active = self._proxy.kill_switch_active()
        text = "Status: ACTIVE" if active else "Status: INACTIVE"
        color = (247, 37, 133) if active else (123, 237, 159)
        dpg.set_value("ks_status_text", text)
        dpg.configure_item("ks_status_text", color=color)

    def _refresh_circuit_breaker(self, _payload) -> None:
        state = self._proxy.circuit_breaker_state()
        colors = {"CLOSED": (123, 237, 159), "OPEN": (247, 37, 133), "HALF_OPEN": (255, 214, 10)}
        color = colors.get(state["state"], (200, 200, 200))
        dpg.set_value("cb_state_text", f"State: {state['state']}  ({state['failures']}/{state['threshold']} failures)")
        dpg.configure_item("cb_state_text", color=color)
        progress = state["failures"] / state["threshold"] if state["threshold"] > 0 else 0
        dpg.set_value("cb_progress", min(progress, 1.0))
```

**Step 3: Launch and verify manually**

```bash
uv run python -m src.gui
```

Expected: Control panel visible on launch with all widgets. Click sidebar icons to switch (other panels will be empty stubs for now).

**Step 4: Commit**

```bash
git add src/gui/panels/base.py src/gui/panels/control.py
git commit -m "feat(gui): implement ControlPanel with kill switch, circuit breaker, risk profile"
```

---

## [DONE] Task 10: AWSPanel

**Files:**
- Create: `src/gui/panels/aws.py`

**Step 1: Implement `src/gui/panels/aws.py`**

```python
from __future__ import annotations

import dearpygui.dearpygui as dpg

from src.gui.event_bus import AppEventBus
from src.gui.panels.base import BasePanel

QUEUE_NAMES = ["market_candidates", "enriched_signals", "trade_decisions", "execution_results"]
METRIC_NAMES = ["DecisionCount", "GrokError", "OrderFill", "DailyPnL"]


class AWSPanel(BasePanel):
    def __init__(self, bus: AppEventBus) -> None:
        super().__init__(bus, tag="panel_aws")

    def build(self, visible: bool = True) -> None:
        with dpg.child_window(tag=self._tag, show=visible, border=False):
            dpg.add_text("â˜ AWS PANEL", color=(76, 201, 240))
            dpg.add_separator()
            dpg.add_spacer(height=8)

            # SQS
            dpg.add_text("SQS Queue Depths", color=(76, 201, 240))
            for name in QUEUE_NAMES:
                with dpg.group(horizontal=True):
                    dpg.add_text(f"{name}:", indent=10)
                    dpg.add_text("â€”", tag=f"sqs_{name}")
            dpg.add_spacer(height=12)

            # ECS
            dpg.add_text("ECS Tasks", color=(76, 201, 240))
            dpg.add_text("â€”", tag="ecs_tasks_text")
            dpg.add_spacer(height=12)

            # CloudWatch
            dpg.add_text("CloudWatch Metrics (last 1h)", color=(76, 201, 240))
            for metric in METRIC_NAMES:
                with dpg.group(horizontal=True):
                    dpg.add_text(f"{metric}:", indent=10)
                    dpg.add_text("â€”", tag=f"cw_{metric}")

            self._bus.subscribe("AWS_STATUS", self._on_aws_status)

    def _on_aws_status(self, payload: dict) -> None:
        depths = payload.get("depths", {})
        for name in QUEUE_NAMES:
            val = depths.get(name, -1)
            text = str(val) if val >= 0 else "ERR"
            color = (247, 37, 133) if val < 0 else (255, 214, 10) if val > 10 else (123, 237, 159)
            dpg.set_value(f"sqs_{name}", text)
            dpg.configure_item(f"sqs_{name}", color=color)

        tasks = payload.get("tasks", [])
        if tasks:
            lines = "\n".join(f"  {t['name']}: {t['status']}" for t in tasks)
        else:
            lines = "  No tasks found"
        dpg.set_value("ecs_tasks_text", lines)

        metrics = payload.get("metrics", {})
        for metric in METRIC_NAMES:
            val = metrics.get(metric)
            dpg.set_value(f"cw_{metric}", f"{val:.2f}" if val is not None else "â€”")
```

**Step 2: Launch and verify**

```bash
uv run python -m src.gui
```

Expected: AWS panel shows "â€”" placeholders that update every 2s if AWS credentials are present.

**Step 3: Commit**

```bash
git add src/gui/panels/aws.py
git commit -m "feat(gui): implement AWSPanel with SQS depths, ECS tasks, CloudWatch metrics"
```

---

## [DONE] Task 11: PipelinePanel

**Files:**
- Create: `src/gui/panels/pipeline.py`

**Step 1: Implement `src/gui/panels/pipeline.py`**

```python
from __future__ import annotations

import asyncio
import threading
import traceback
from datetime import datetime, timezone

import dearpygui.dearpygui as dpg

from src.gui.event_bus import AppEventBus
from src.gui.panels.base import BasePanel


class PipelinePanel(BasePanel):
    def __init__(self, bus: AppEventBus) -> None:
        super().__init__(bus, tag="panel_pipeline")

    def build(self, visible: bool = True) -> None:
        with dpg.child_window(tag=self._tag, show=visible, border=False):
            dpg.add_text("â–¶ PIPELINE TEST PANEL", color=(123, 237, 159))
            dpg.add_separator()
            dpg.add_spacer(height=8)

            # Buttons
            dpg.add_button(label="â–¶ Run Ingestion", callback=self._run_ingestion, width=200)
            dpg.add_spacer(height=4)

            # Scoring inputs
            dpg.add_text("Scoring inputs:", color=(150, 150, 150))
            dpg.add_input_text(label="market_id", tag="score_market_id", default_value="test-market-001", width=200)
            dpg.add_input_float(label="implied_prob_market", tag="score_ipm", default_value=0.55, width=200)
            dpg.add_input_float(label="implied_prob_grok", tag="score_ipg", default_value=0.65, width=200)
            dpg.add_input_float(label="agreement_ratio", tag="score_ar", default_value=0.75, width=200)
            dpg.add_input_float(label="source_quality", tag="score_sq", default_value=0.8, width=200)
            dpg.add_input_float(label="signal_stability", tag="score_ss", default_value=0.75, width=200)
            dpg.add_input_float(label="liquidity", tag="score_liq", default_value=50000.0, width=200)
            dpg.add_button(label="â–¶ Run Scoring", callback=self._run_scoring, width=200)
            dpg.add_spacer(height=4)

            # Risk gate inputs
            dpg.add_text("Risk Gate inputs:", color=(150, 150, 150))
            dpg.add_input_int(label="open_positions", tag="rg_positions", default_value=0, width=200)
            dpg.add_input_float(label="daily_loss_pct", tag="rg_loss", default_value=0.0, width=200)
            dpg.add_input_float(label="spread", tag="rg_spread", default_value=0.01, width=200)
            dpg.add_input_float(label="liquidity", tag="rg_liq", default_value=50000.0, width=200)
            dpg.add_button(label="â–¶ Run Risk Gate", callback=self._run_risk_gate, width=200)
            dpg.add_spacer(height=8)

            # Output console
            dpg.add_text("Output:", color=(150, 150, 150))
            dpg.add_input_text(
                tag="pipeline_output",
                multiline=True,
                readonly=True,
                width=-1,
                height=200,
            )
            dpg.add_button(label="Clear", callback=lambda: dpg.set_value("pipeline_output", ""))

    def _append_output(self, line: str) -> None:
        ts = datetime.now(timezone.utc).strftime("%H:%M:%S")
        current = dpg.get_value("pipeline_output") or ""
        dpg.set_value("pipeline_output", current + f"[{ts}] {line}\n")

    def _run_in_thread(self, fn) -> None:
        threading.Thread(target=fn, daemon=True).start()

    def _run_ingestion(self) -> None:
        def task():
            try:
                from src.ingestion.worker import run_ingestion_cycle
                from src.ingestion.polymarket_client import PolymarketClient

                class MockPublisher:
                    def __init__(self): self.results = []
                    def publish(self, event): self.results.append(event)

                mock_pub = MockPublisher()
                count = asyncio.run(run_ingestion_cycle(publisher=mock_pub))
                self._bus.publish("LOG_LINE", {"level": "info", "message": f"ingestion complete: {count} markets published"})
                for r in mock_pub.results[:5]:
                    self._bus.publish("LOG_LINE", {"level": "info", "message": f"  market: {getattr(r, 'market_id', r)}"})
            except Exception:
                self._bus.publish("LOG_LINE", {"level": "error", "message": traceback.format_exc()})
        self._run_in_thread(task)

    def _run_scoring(self) -> None:
        def task():
            try:
                from src.scoring.engine import ScoringEngine
                result = ScoringEngine().compute(
                    market_id=dpg.get_value("score_market_id"),
                    implied_prob_market=dpg.get_value("score_ipm"),
                    implied_prob_grok=dpg.get_value("score_ipg"),
                    agreement_ratio=dpg.get_value("score_ar"),
                    source_quality=dpg.get_value("score_sq"),
                    signal_stability=dpg.get_value("score_ss"),
                    liquidity=dpg.get_value("score_liq"),
                )
                self._bus.publish("LOG_LINE", {"level": "info", "message":
                    f"scoring: edge={result.edge_score:.4f} confidence={result.final_confidence:.4f} "
                    f"passes_gate={result.passes_gate} side={result.side}"})
            except Exception:
                self._bus.publish("LOG_LINE", {"level": "error", "message": traceback.format_exc()})
        self._run_in_thread(task)

    def _run_risk_gate(self) -> None:
        def task():
            try:
                from src.risk.gate import RiskGate
                from src.db.models import RiskProfileConfig
                from src.config import settings
                # Use a default profile for testing
                profile = RiskProfileConfig(
                    name=str(settings.risk_profile),
                    max_loss_day_pct=5.0,
                    max_stake_trade_pct=2.0,
                    max_open_positions=5,
                    kelly_fraction=0.25,
                    kelly_cap_pct=3.0,
                )
                result = RiskGate().evaluate(
                    profile=profile,
                    current_open_positions=dpg.get_value("rg_positions"),
                    daily_loss_pct=dpg.get_value("rg_loss"),
                    spread=dpg.get_value("rg_spread"),
                    liquidity=dpg.get_value("rg_liq"),
                )
                status = "APPROVED" if result.approved else f"REJECTED: {result.rejection_reason}"
                level = "info" if result.approved else "warning"
                self._bus.publish("LOG_LINE", {"level": level, "message": f"risk gate: {status}"})
            except Exception:
                self._bus.publish("LOG_LINE", {"level": "error", "message": traceback.format_exc()})
        self._run_in_thread(task)
```

**Step 2: Launch and verify each button manually**

```bash
uv run python -m src.gui
```

Expected: Pipeline panel shows input fields and buttons. Output console fills on each run.

**Step 3: Commit**

```bash
git add src/gui/panels/pipeline.py
git commit -m "feat(gui): implement PipelinePanel with scoring, risk gate, ingestion test runners"
```

---

## [DONE] Task 12: LogPanel

**Files:**
- Create: `src/gui/panels/logs.py`

**Step 1: Implement `src/gui/panels/logs.py`**

```python
from __future__ import annotations

from collections import deque
from typing import Any

import dearpygui.dearpygui as dpg

from src.gui.event_bus import AppEventBus
from src.gui.models.log_capture import LogCapture
from src.gui.panels.base import BasePanel

LEVEL_COLORS = {
    "debug": (150, 150, 150),
    "info": (76, 201, 240),
    "warning": (255, 214, 10),
    "warn": (255, 214, 10),
    "error": (247, 37, 133),
    "critical": (247, 37, 133),
}
MAX_LINES = 500


class LogPanel(BasePanel):
    def __init__(self, bus: AppEventBus, capture: LogCapture) -> None:
        super().__init__(bus, tag="panel_logs")
        self._capture = capture
        self._active_levels: set[str] = {"debug", "info", "warning", "warn", "error", "critical"}
        self._filter_text = ""
        self._lines: deque[dict[str, Any]] = deque(maxlen=MAX_LINES)

    def build(self, visible: bool = True) -> None:
        with dpg.child_window(tag=self._tag, show=visible, border=False):
            dpg.add_text("â‰¡ LIVE LOGS", color=(255, 214, 10))
            dpg.add_separator()
            dpg.add_spacer(height=4)

            # Level filter buttons
            with dpg.group(horizontal=True):
                for level in ["debug", "info", "warning", "error"]:
                    color = LEVEL_COLORS[level]
                    dpg.add_button(
                        label=level.upper(),
                        tag=f"log_filter_{level}",
                        callback=lambda s, a, u=level: self._toggle_level(u),
                        width=70,
                    )
                dpg.add_input_text(
                    tag="log_filter_text",
                    hint="filter...",
                    width=200,
                    callback=self._on_filter_text,
                )
                dpg.add_button(label="Clear", callback=self._clear_logs)

            dpg.add_spacer(height=4)
            dpg.add_input_text(
                tag="log_output",
                multiline=True,
                readonly=True,
                width=-1,
                height=-1,
            )

        self._bus.subscribe("LOG_LINE", self._on_log_line)

    def _toggle_level(self, level: str) -> None:
        if level in self._active_levels:
            self._active_levels.discard(level)
        else:
            self._active_levels.add(level)
        self._redraw()

    def _on_filter_text(self, sender, value: str) -> None:
        self._filter_text = value.lower()
        self._redraw()

    def _on_log_line(self, payload: dict[str, Any]) -> None:
        self._lines.append(payload)
        self._redraw()

    def _redraw(self) -> None:
        visible = [
            line for line in self._lines
            if line.get("level", "info") in self._active_levels
            and (not self._filter_text or self._filter_text in line.get("message", "").lower())
        ]
        text = "\n".join(
            f"[{l.get('level','info').upper()[:4]}] {l.get('logger','')} {l.get('message','')}"
            for l in visible[-200:]
        )
        dpg.set_value("log_output", text)

    def _clear_logs(self) -> None:
        self._lines.clear()
        dpg.set_value("log_output", "")
```

**Step 2: Verify manually**

```bash
uv run python -m src.gui
```

Expected: Logs panel shows live structlog output from the running poller thread.

**Step 3: Commit**

```bash
git add src/gui/panels/logs.py
git commit -m "feat(gui): implement LogPanel with level filter and live structlog stream"
```

---

## [DONE] Task 13: PositionsPanel

**Files:**
- Create: `src/gui/panels/positions.py`

**Step 1: Implement `src/gui/panels/positions.py`**

```python
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

import dearpygui.dearpygui as dpg

from src.gui.event_bus import AppEventBus
from src.gui.panels.base import BasePanel


class PositionsPanel(BasePanel):
    def __init__(self, bus: AppEventBus) -> None:
        super().__init__(bus, tag="panel_positions")

    def build(self, visible: bool = True) -> None:
        with dpg.child_window(tag=self._tag, show=visible, border=False):
            dpg.add_text("ðŸ“Š POSITIONS & PnL", color=(181, 228, 140))
            dpg.add_separator()
            dpg.add_spacer(height=8)

            # Summary row
            with dpg.group(horizontal=True):
                dpg.add_text("Open Positions:"); dpg.add_text("â€”", tag="pos_count", color=(123, 237, 159))
                dpg.add_spacer(width=20)
                dpg.add_text("Daily PnL:"); dpg.add_text("â€”", tag="pos_pnl", color=(123, 237, 159))
                dpg.add_spacer(width=20)
                dpg.add_text("Martingale Step:"); dpg.add_text("â€”", tag="pos_mart_step")
            dpg.add_spacer(height=4)
            with dpg.group(horizontal=True):
                dpg.add_text("Bankroll (USDC):")
                dpg.add_input_float(tag="pos_bankroll", default_value=0.0, width=120, step=0)
            dpg.add_spacer(height=12)

            # Positions table
            with dpg.table(
                tag="positions_table",
                header_row=True,
                borders_innerH=True,
                borders_outerH=True,
                borders_innerV=True,
                borders_outerV=True,
                row_background=True,
                resizable=True,
                width=-1,
            ):
                dpg.add_table_column(label="Market ID")
                dpg.add_table_column(label="Side")
                dpg.add_table_column(label="Entry")
                dpg.add_table_column(label="Size")
                dpg.add_table_column(label="PnL")
                dpg.add_table_column(label="State")
                dpg.add_table_column(label="Age")

        self._bus.subscribe("DATA_UPDATED", self._on_data_updated)
        self._bus.subscribe("AWS_STATUS", self._on_aws_status)

    def _on_data_updated(self, payload: dict[str, Any]) -> None:
        positions = payload.get("positions", [])
        session = payload.get("martingale_session")

        dpg.set_value("pos_count", str(len(positions)))

        if session:
            step = session.get("step", 0)
            max_steps = session.get("max_steps", "?")
            dpg.set_value("pos_mart_step", f"{step}/{max_steps}")
        else:
            dpg.set_value("pos_mart_step", "â€”")

        # Rebuild table rows
        dpg.delete_item("positions_table", children_only=True, slot=1)
        now = datetime.now(timezone.utc)
        for pos in positions:
            with dpg.table_row(parent="positions_table"):
                dpg.add_text(str(pos.get("market_id", "â€”")))
                dpg.add_text(str(pos.get("side", "â€”")))
                dpg.add_text(f"{float(pos.get('entry_price', 0)):.4f}")
                dpg.add_text(f"{float(pos.get('size', 0)):.2f}")
                pnl = float(pos.get("pnl_unrealized", 0))
                pnl_color = (123, 237, 159) if pnl >= 0 else (247, 37, 133)
                dpg.add_text(f"{pnl:+.2f}", color=pnl_color)
                dpg.add_text(str(pos.get("state", "â€”")))
                opened = pos.get("opened_at")
                if opened:
                    try:
                        dt = datetime.fromisoformat(str(opened).replace("Z", "+00:00"))
                        age = int((now - dt).total_seconds() // 60)
                        dpg.add_text(f"{age}m")
                    except Exception:
                        dpg.add_text("â€”")
                else:
                    dpg.add_text("â€”")

    def _on_aws_status(self, payload: dict[str, Any]) -> None:
        metrics = payload.get("metrics", {})
        pnl = metrics.get("DailyPnL")
        if pnl is not None:
            color = (123, 237, 159) if pnl >= 0 else (247, 37, 133)
            dpg.set_value("pos_pnl", f"{pnl:+.2f} USDC")
            dpg.configure_item("pos_pnl", color=color)
```

**Step 2: Verify manually**

```bash
uv run python -m src.gui
```

Expected: Positions panel shows summary stats and an empty table. With real AWS credentials the table populates from DynamoDB.

**Step 3: Commit**

```bash
git add src/gui/panels/positions.py
git commit -m "feat(gui): implement PositionsPanel with DynamoDB table and PnL stats"
```

---

## [DONE] Task 14: Wire panels into `__main__.py` + end-to-end smoke test

**Files:**
- Modify: `src/gui/__main__.py` (remove stub imports, confirm all panels registered)

**Step 1: Ensure all panel imports resolve**

```bash
uv run python -c "
from src.gui.panels import control, aws, pipeline, logs, positions
print('All panels import OK')
"
```

Expected: `All panels import OK`

**Step 2: Run in mock mode (no AWS needed)**

```bash
POLYMARKET_GUI_MOCK=1 uv run python -m src.gui
```

Expected: Window opens, sidebar switches panels, no errors in terminal.

**Step 3: Run full test suite**

```bash
uv run pytest tests/gui/ -v
```

Expected: All tests PASS.

**Step 4: Add `.superpowers/` to `.gitignore`**

```bash
echo ".superpowers/" >> .gitignore
git add .gitignore
```

**Step 5: Final commit**

```bash
git add src/gui/
git commit -m "feat(gui): complete local dashboard â€” all 5 panels wired and smoke-tested"
```

---

## Running the Dashboard

```bash
# With real AWS credentials
uv run python -m src.gui

# Without AWS (mock data)
POLYMARKET_GUI_MOCK=1 uv run python -m src.gui
```
