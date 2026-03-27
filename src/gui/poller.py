from __future__ import annotations

import threading
from typing import Any, Protocol

import structlog

from src.config import settings
from src.gui.event_bus import AppEventBus

logger = structlog.get_logger()


class ControlStateReader(Protocol):
    def kill_switch_active(self) -> bool: ...

    def circuit_breaker_state(self) -> dict[str, Any]: ...


class DynamoReaderLike(Protocol):
    def get_open_positions(self) -> list[dict[str, Any]]: ...

    def get_active_martingale_session(self) -> dict[str, Any] | None: ...


class AWSReaderLike(Protocol):
    def get_queue_depths(self) -> dict[str, int]: ...

    def get_ecs_tasks(self) -> list[dict[str, str]]: ...

    def get_cloudwatch_metrics(self) -> dict[str, float | None]: ...


class BackgroundPoller:
    def __init__(
        self,
        bus: AppEventBus,
        dynamo: DynamoReaderLike,
        aws: AWSReaderLike,
        control: ControlStateReader | None = None,
        paper_repo: Any | None = None,
        paper_mode: bool = False,
        interval: float = 2.0,
    ) -> None:
        self._bus = bus
        self._dynamo = dynamo
        self._aws = aws
        self._control = control
        self._paper_repo = paper_repo
        self._paper_mode = paper_mode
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
        # Keep control status polling off the UI thread.
        try:
            if self._control is not None:
                self._bus.publish(
                    "CONTROL_STATUS",
                    {
                        "kill_switch_active": self._control.kill_switch_active(),
                        "circuit_breaker": self._control.circuit_breaker_state(),
                    },
                )
            else:
                self._bus.publish("CONTROL_STATUS", {})
        except Exception as exc:
            logger.warning("poller.control_error", error=str(exc))
            self._bus.publish("CONTROL_STATUS", {})

        try:
            positions = self._dynamo.get_open_positions()
            session = self._dynamo.get_active_martingale_session()
            self._bus.publish(
                "DATA_UPDATED",
                {"positions": positions, "martingale_session": session},
            )
        except Exception as exc:
            logger.warning("poller.dynamo_error", error=str(exc))

        if settings.paper_mode and self._paper_repo is not None:
            try:
                paper_session = self._paper_repo.get_active_session()
                open_positions = (
                    self._paper_repo.list_open_positions(session_id=paper_session.session_id)
                    if paper_session is not None
                    else []
                )
                self._bus.publish(
                    "PAPER_DATA_UPDATED",
                    {
                        "session": paper_session.model_dump() if paper_session else None,
                        "open_positions": [pos.model_dump() for pos in open_positions],
                    },
                )
            except Exception as exc:
                logger.warning("poller.paper_error", error=str(exc))

        try:
            depths = self._aws.get_queue_depths()
            tasks = self._aws.get_ecs_tasks()
            metrics = self._aws.get_cloudwatch_metrics()
            self._bus.publish(
                "AWS_STATUS",
                {"depths": depths, "tasks": tasks, "metrics": metrics},
            )
        except Exception as exc:
            logger.warning("poller.aws_error", error=str(exc))
