from __future__ import annotations

import os

from src.config import settings
from src.gui.app import App, PANEL_REGISTRY
from src.gui.event_bus import AppEventBus
from src.gui.poller import AWSReaderLike, BackgroundPoller, DynamoReaderLike
from src.paper_trading.event_helpers import publish_paper_log_line as _publish_paper_log_line
from src.paper_trading.event_helpers import publish_paper_status as _publish_paper_status

MOCK_MODE = os.getenv("POLYMARKET_GUI_MOCK", "0") == "1"


class _ProgramScanController:
    def __init__(self, *, bus: AppEventBus, runtime: object, resolver: object) -> None:
        self._bus = bus
        self._runtime = runtime
        self._resolver = resolver

    def bootstrap(self) -> None:
        self._set_scan_enabled(False)
        self._start_threads()
        self._publish_status(reason="program scan idle on startup")

    def start_scan(self) -> None:
        self._start_threads()
        self._set_scan_enabled(True)
        self._publish_status(reason="program scan started from control panel")

    def stop_scan(self) -> None:
        self._set_scan_enabled(False)
        self._publish_status(reason="program scan stopped from control panel")

    def is_scan_enabled(self) -> bool:
        runtime_enabled = getattr(self._runtime, "is_scan_enabled", lambda: False)()
        resolver_enabled = getattr(self._resolver, "is_scan_enabled", lambda: False)()
        return bool(runtime_enabled or resolver_enabled)

    def _start_threads(self) -> None:
        getattr(self._runtime, "start")()
        getattr(self._resolver, "start")()

    def _set_scan_enabled(self, enabled: bool) -> None:
        getattr(self._runtime, "set_scan_enabled")(enabled)
        getattr(self._resolver, "set_scan_enabled")(enabled)

    def _publish_status(self, *, reason: str) -> None:
        enabled = self.is_scan_enabled()
        self._bus.publish(
            "PROGRAM_SCAN_STATUS",
            {
                "enabled": enabled,
                "state": "RUNNING" if enabled else "STOPPED",
                "reason": reason,
            },
        )


class _MockDynamoReader:
    def get_open_positions(self) -> list[dict[str, object]]:
        return [
            {"market_id": "MKT-001", "side": "YES", "entry_price": 0.55, "size": 12.5, "pnl_unrealized": 2.4, "state": "OPEN", "opened_at": "2026-03-15T12:00:00+00:00"},
            {"market_id": "MKT-003", "side": "NO", "entry_price": 0.48, "size": 25.0, "pnl_unrealized": 0.1, "state": "OPEN", "opened_at": "2026-03-15T13:45:00+00:00"},
        ]

    def get_active_martingale_session(self) -> dict[str, object] | None:
        return {"step": 2, "max_steps": 5, "status": "ACTIVE", "strategy": "CLASSIC"}

    def get_account_balance_allowance(self) -> dict[str, object] | None:
        return {"account_balance": 1000.0, "account_allowance": 1000.0}


class _MockAWSReader:
    def get_queue_depths(self) -> dict[str, int]:
        return {
            "market_candidates": 12,
            "enriched_signals": 5,
            "trade_decisions": 3,
            "execution_results": 0,
        }

    def get_ecs_tasks(self) -> list[dict[str, str]]:
        return [
            {"name": "ingestion-worker", "status": "RUNNING"},
            {"name": "enrichment-worker", "status": "RUNNING"},
            {"name": "execution-worker", "status": "RUNNING"},
            {"name": "decision-engine", "status": "PENDING"},
        ]

    def get_cloudwatch_metrics(self) -> dict[str, float | None]:
        return {
            "DecisionCount": 47.0,
            "GrokError": 2.0,
            "OrderFill": 12.0,
            "DailyPnL": 14.2,
        }


def _build_models() -> tuple[DynamoReaderLike, AWSReaderLike]:
    if MOCK_MODE:
        return _MockDynamoReader(), _MockAWSReader()

    from src.config import settings
    from src.gui.models.aws_reader import AWSReader
    from src.gui.models.dynamo_reader import DynamoReader

    dynamo = DynamoReader(
        table_prefix=settings.dynamodb_table_prefix,
        region=settings.aws_region,
        polymarket_host=settings.polymarket_host,
        polymarket_api_key=settings.polymarket_api_key,
        polymarket_api_secret=settings.polymarket_api_secret,
        polymarket_api_passphrase=settings.polymarket_api_passphrase,
        polymarket_funder_address=settings.polymarket_funder_address,
        polymarket_private_key=settings.polymarket_private_key,
        polymarket_signature_type=settings.polymarket_signature_type,
    )
    aws = AWSReader(
        queue_urls={
            "market_candidates": settings.sqs_market_candidates_url,
            "enriched_signals": settings.sqs_enriched_signals_url,
            "trade_decisions": settings.sqs_trade_decisions_url,
            "execution_results": settings.sqs_execution_results_url,
        },
        ecs_cluster=settings.ecs_cluster,
        region=settings.aws_region,
    )
    return dynamo, aws


def main() -> None:
    bus = AppEventBus()
    dynamo, aws = _build_models()

    from src.observability.logging_setup import configure_logging

    configure_logging()

    from src.gui.models.log_capture import LogCapture

    log_capture = LogCapture()
    log_capture.install()

    from src.gui.models.control_proxy import ControlProxy
    from src.gui.panels import control, paper, pipeline
    from src.paper_trading.replay import MartingaleReplayEngine
    from src.paper_trading.repository import PaperRepository
    from src.paper_trading.resolver import PaperMarketResolver
    from src.paper_trading.runtime import PaperTradingRuntime
    from src.paper_trading.session import PaperSessionManager

    control_proxy = ControlProxy()

    paper_repo = PaperRepository(prefix=settings.dynamodb_table_prefix)
    paper_session_manager = PaperSessionManager(repository=paper_repo)
    if settings.paper_mode:
        paper_session_manager.load_or_create()
    paper_replay_engine = MartingaleReplayEngine(repository=paper_repo)
    paper_runtime = PaperTradingRuntime(
        bus=bus,
        repository=paper_repo,
        session_manager=paper_session_manager,
        poll_seconds=settings.paper_scan_interval_sec,
        market_limit=settings.paper_scan_market_limit,
    )
    paper_resolver = PaperMarketResolver(
        session_manager=paper_session_manager,
        repository=paper_repo,
        event_bus=bus,
        interval_sec=settings.paper_snapshot_interval_sec,
    )
    scan_controller = _ProgramScanController(bus=bus, runtime=paper_runtime, resolver=paper_resolver)
    _publish_paper_status(
        bus,
        source="main",
        scope="engine",
        state="STOPPED",
        message="paper monitoring bootstrap",
        reason="application startup",
    )
    _publish_paper_log_line(
        bus,
        source="main",
        message="paper monitoring bootstrap",
        state="STOPPED",
        interval_sec=settings.paper_snapshot_interval_sec,
    )
    scan_controller.bootstrap()

    poller = BackgroundPoller(
        bus=bus,
        dynamo=dynamo,
        aws=aws,
        control=control_proxy,
        paper_repo=paper_repo,
        paper_mode=settings.paper_mode,
    )

    PANEL_REGISTRY["control"] = control.ControlPanel(
        bus=bus,
        proxy=control_proxy,
        log_capture=log_capture,
        scan_controller=scan_controller,
    )
    PANEL_REGISTRY["pipeline"] = pipeline.PipelinePanel(bus=bus)
    PANEL_REGISTRY["paper"] = paper.PaperPanel(
        bus=bus,
        repository=paper_repo,
        session_manager=paper_session_manager,
        replay_engine=paper_replay_engine,
        enabled=settings.paper_mode,
    )

    poller.start()
    app = App(bus=bus)
    try:
        app.run()
    finally:
        _publish_paper_status(
            bus,
            source="main",
            scope="engine",
            state="STOPPED",
            message="paper monitoring shutdown",
            reason="application shutdown",
        )
        _publish_paper_log_line(
            bus,
            source="main",
            message="paper monitoring shutdown",
            state="STOPPED",
        )
        poller.stop()
        paper_runtime.stop()
        if paper_resolver is not None:
            paper_resolver.stop()
        log_capture.uninstall()


if __name__ == "__main__":
    main()
