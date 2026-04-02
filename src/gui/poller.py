from __future__ import annotations

import threading
from typing import Any, Protocol

import structlog

from src.config import settings
from src.gui.event_bus import AppEventBus
from src.gui.models.live_exposure_view import LiveExposureView
from src.paper_trading.event_helpers import publish_paper_log_line as _publish_paper_log_line
from src.paper_trading.event_helpers import publish_paper_status as _publish_paper_status

logger = structlog.get_logger()


class ControlStateReader(Protocol):
    def kill_switch_active(self) -> bool: ...

    def circuit_breaker_state(self) -> dict[str, Any]: ...


class DynamoReaderLike(Protocol):
    def get_open_positions(self) -> list[dict[str, Any]]: ...

    def get_active_martingale_session(self) -> dict[str, Any] | None: ...

    def get_account_balance_allowance(self) -> dict[str, Any] | None: ...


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
        open_orders_fetcher: Any | None = None,
        live_exposure_view: LiveExposureView | None = None,
        interval: float = 2.0,
    ) -> None:
        self._bus = bus
        self._dynamo = dynamo
        self._aws = aws
        self._control = control
        self._paper_repo = paper_repo
        self._paper_mode = paper_mode
        self._open_orders_fetcher = open_orders_fetcher
        self._live_exposure_view = live_exposure_view or LiveExposureView()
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
            self._stop_event.wait(self._current_interval())

    def _current_interval(self) -> float:
        if self._paper_mode or settings.paper_mode:
            return self._interval
        try:
            return max(float(getattr(settings, "live_orders_refresh_sec", self._interval)), 0.1)
        except Exception:
            return self._interval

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
            account_balance = None
            try:
                account_balance = self._dynamo.get_account_balance_allowance()
            except Exception as exc:
                logger.warning("poller.account_balance_error", error=str(exc))
            live_orders: list[dict[str, Any]] | None
            live_orders_error: str | None = None
            if self._paper_mode or settings.paper_mode:
                live_orders = []
            elif self._open_orders_fetcher is None:
                live_orders = []
            else:
                try:
                    fetched = self._open_orders_fetcher.fetch_open_orders()
                    failed = bool(getattr(self._open_orders_fetcher, "last_fetch_failed", False))
                    if failed:
                        live_orders = None
                        live_orders_error = "open orders fetch failed"
                    elif isinstance(fetched, list):
                        live_orders = fetched
                    else:
                        live_orders = []
                except Exception as exc:
                    live_orders = None
                    live_orders_error = str(exc)
                    logger.warning("poller.open_orders_error", error=str(exc))

            exposure_payload = self._live_exposure_view.build(
                open_orders=live_orders,
                positions=positions if isinstance(positions, list) else [],
                error=live_orders_error,
            )
            self._bus.publish(
                "DATA_UPDATED",
                {
                    "positions": positions,
                    "martingale_session": session,
                    "account_balance": account_balance,
                    "live_exposure_rows": exposure_payload["rows"],
                    "live_exposure_is_stale": exposure_payload["is_stale"],
                    "live_exposure_last_error": exposure_payload["last_error"],
                    "live_exposure_last_success_at": exposure_payload["last_success_at"],
                },
            )
        except Exception as exc:
            logger.warning("poller.dynamo_error", error=str(exc))

        if settings.paper_mode and self._paper_repo is not None:
            storage_available = True
            if hasattr(self._paper_repo, "is_storage_available"):
                try:
                    storage_available = bool(self._paper_repo.is_storage_available())
                except Exception as exc:
                    storage_available = False
                    logger.warning("poller.paper_storage_probe_failed", error=str(exc))
                    _publish_paper_status(
                        self._bus,
                        source="poller",
                        scope="scan",
                        state="ERROR",
                        reason="paper storage probe failed",
                        error=str(exc),
                    )
                    _publish_paper_log_line(
                        self._bus,
                        source="poller",
                        level="warning",
                        message="paper storage probe failed",
                        error=str(exc),
                    )
            if not storage_available:
                _publish_paper_status(
                    self._bus,
                    source="poller",
                    scope="scan",
                    state="ERROR",
                    reason="paper storage unavailable",
                    storage_available=False,
                )
                _publish_paper_log_line(
                    self._bus,
                    source="poller",
                    level="warning",
                    message="paper storage unavailable",
                )
            else:
                _publish_paper_status(
                    self._bus,
                    source="poller",
                    scope="scan",
                    state="SCANNING",
                    reason="snapshot refresh",
                    storage_available=True,
                )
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
                    _publish_paper_status(
                        self._bus,
                        source="poller",
                        scope="scan",
                        state="IDLE",
                        session_id=paper_session.session_id if paper_session else None,
                        open_positions=len(open_positions),
                        storage_available=True,
                    )
                    _publish_paper_log_line(
                        self._bus,
                        source="poller",
                        message="paper snapshot refreshed",
                        session_id=paper_session.session_id if paper_session else None,
                        open_positions=len(open_positions),
                    )
                except Exception as exc:
                    logger.warning("poller.paper_error", error=str(exc))
                    _publish_paper_status(
                        self._bus,
                        source="poller",
                        scope="scan",
                        state="ERROR",
                        reason="paper snapshot refresh failed",
                        error=str(exc),
                    )
                    _publish_paper_log_line(
                        self._bus,
                        source="poller",
                        level="warning",
                        message="paper snapshot refresh failed",
                        state="ERROR",
                        error=str(exc),
                    )
                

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
