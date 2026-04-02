from __future__ import annotations

import asyncio
import threading

import structlog

from src.execution.clob_client import CLOBClient, CLOBError

logger = structlog.get_logger()


class OrderHeartbeatService:
    """Keep Polymarket heartbeat alive while live trading runtime is active."""

    def __init__(self, *, clob_client: CLOBClient, interval_sec: float = 5.0) -> None:
        self._clob_client = clob_client
        self._interval_sec = max(float(interval_sec), 1.0)
        self._heartbeat_id = ""
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        thread = self._thread
        if thread is not None and thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(
            target=self._loop,
            daemon=True,
            name="order-heartbeat-service",
        )
        self._thread.start()
        logger.info("order_heartbeat.started", interval_sec=self._interval_sec)

    def stop(self) -> None:
        self._stop_event.set()
        thread = self._thread
        if thread is not None:
            thread.join(timeout=5)
        logger.info("order_heartbeat.stopped")

    def _loop(self) -> None:
        while not self._stop_event.is_set():
            try:
                next_heartbeat_id = asyncio.run(self._clob_client.post_heartbeat(self._heartbeat_id))
                if next_heartbeat_id:
                    self._heartbeat_id = str(next_heartbeat_id).strip()
                logger.debug("order_heartbeat.sent", session_active=bool(self._heartbeat_id))
            except CLOBError as exc:
                error_str = str(exc)
                if "Invalid Heartbeat ID" in error_str:
                    # Polymarket expects the first heartbeat to use an empty string
                    # and every subsequent request to use the latest server-issued
                    # heartbeat_id. When local state drifts, reset and bootstrap.
                    self._heartbeat_id = ""
                    logger.info("order_heartbeat.session_reset", reason="invalid heartbeat id")
                else:
                    logger.warning("order_heartbeat.failed", error=error_str)
            except Exception as exc:
                logger.warning("order_heartbeat.unexpected_error", error=str(exc))
            self._stop_event.wait(timeout=self._interval_sec)
