from __future__ import annotations

import asyncio
import os
import threading
from pathlib import Path
from typing import Any, cast

from src.config import settings
from src.enrichment.gemini_text_client import GeminiTextClient
from src.events.schemas import utc_now
from src.gui.app import App, PANEL_REGISTRY
from src.gui.event_bus import AppEventBus
from src.gui.models.dynamo_reader import DynamoReader
from src.ingestion.polymarket_client import PolymarketClient
from src.messaging.sqs import SQSPublisher
from src.gui.poller import AWSReaderLike, BackgroundPoller, DynamoReaderLike
from src.live_trading.runtime import LiveTradingRuntime
from src.wallet_copy import WalletCopyConfig, WalletCopyRuntime
from src.paper_trading.event_helpers import publish_paper_log_line as _publish_paper_log_line
from src.paper_trading.event_helpers import publish_paper_status as _publish_paper_status

MOCK_MODE = os.getenv("POLYMARKET_GUI_MOCK", "0") == "1"


def _build_rotating_gemini_client(api_keys: str, model: str) -> GeminiTextClient | None:
    key_string = str(api_keys or "").strip()
    if not key_string:
        return None

    from src.enrichment.rotating_gemini_client import RotatingGeminiClient

    return cast(
        GeminiTextClient,
        RotatingGeminiClient.from_key_string(key_string, model=model),
    )


def _build_provider_mesh() -> Any | None:
    if not settings.provider_mesh_enabled:
        return None

    from src.enrichment.provider_mesh import ProviderMeshFacade

    return ProviderMeshFacade.from_settings(settings)


class _PaperProgramScanController:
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
        if not settings.paper_mode:
            self._set_scan_enabled(False)
            _publish_paper_status(
                self._bus,
                source="scan-controller",
                scope="engine",
                state="STOPPED",
                reason="program scan blocked: paper mode disabled",
            )
            _publish_paper_log_line(
                self._bus,
                source="scan-controller",
                level="warning",
                message="program scan ignored because Paper Mode is OFF; enable Paper Mode then press START",
                state="STOPPED",
            )
            self._publish_status(reason="program scan blocked: paper mode disabled")
            return
        self._set_scan_enabled(True)
        self._publish_status(reason="program scan started from control panel")

    def stop_scan(self) -> None:
        self._set_scan_enabled(False)
        self._publish_status(reason="program scan stopped from control panel")

    def is_scan_enabled(self) -> bool:
        runtime_enabled = getattr(self._runtime, "is_scan_enabled", lambda: False)()
        resolver_enabled = getattr(self._resolver, "is_scan_enabled", lambda: False)()
        return bool(settings.paper_mode and (runtime_enabled or resolver_enabled))

    def _start_threads(self) -> None:
        getattr(self._runtime, "start")()
        getattr(self._resolver, "start")()

    def _set_scan_enabled(self, enabled: bool) -> None:
        getattr(self._runtime, "set_scan_enabled")(enabled)
        getattr(self._resolver, "set_scan_enabled")(enabled)

    def _publish_status(self, *, reason: str) -> None:
        enabled = self.is_scan_enabled()
        self._bus.publish(
            "PAPER_PROGRAM_SCAN_STATUS",
            {
                "enabled": enabled,
                "state": "RUNNING" if enabled else "STOPPED",
                "reason": reason,
            },
        )


class _LiveProgramScanController:
    def __init__(self, *, bus: AppEventBus, backend: object | None = None) -> None:
        self._bus = bus
        self._backend = backend

    def bootstrap(self) -> None:
        self._publish_status(reason="live program scan idle on startup")

    def start_scan(self) -> None:
        if settings.paper_mode:
            self._set_scan_enabled(False)
            self._publish_status(reason="live program scan blocked: paper mode enabled")
            return
        if not self.is_scan_available():
            self._publish_status(reason="live program scan unavailable: no live worker backend")
            return
        self._start_backend()
        self._set_scan_enabled(True)
        self._publish_status(reason="live program scan started from control panel")

    def stop_scan(self) -> None:
        self._set_scan_enabled(False)
        self._publish_status(reason="live program scan stopped from control panel")

    def is_scan_enabled(self) -> bool:
        if not self.is_scan_available():
            return False
        return bool(getattr(self._backend, "is_scan_enabled")())

    def is_scan_available(self) -> bool:
        backend = self._backend
        if backend is None:
            return False
        return all(
            callable(getattr(backend, attr, None))
            for attr in ("start", "set_scan_enabled", "is_scan_enabled")
        )

    def _start_backend(self) -> None:
        if self.is_scan_available():
            getattr(self._backend, "start")()

    def _set_scan_enabled(self, enabled: bool) -> None:
        if self.is_scan_available():
            getattr(self._backend, "set_scan_enabled")(enabled)

    def _publish_status(self, *, reason: str) -> None:
        available = self.is_scan_available() and not settings.paper_mode
        enabled = self.is_scan_enabled()
        state = "RUNNING" if enabled else "STOPPED"
        if not available:
            state = "UNAVAILABLE" if not settings.paper_mode else "STOPPED"
        self._bus.publish(
            "LIVE_PROGRAM_SCAN_STATUS",
            {
                "enabled": enabled,
                "state": state,
                "reason": reason,
                "available": available,
            },
        )

    def shutdown(self) -> None:
        backend = self._backend
        if backend is not None and callable(getattr(backend, "stop", None)):
            getattr(backend, "stop")()
        self._publish_status(reason="live program scan shutdown")



class _WalletCopyRuntimeController:
    def __init__(self, *, bus: AppEventBus, wallet_copy_payload: dict[str, object] | None) -> None:
        self._bus = bus
        self._config = WalletCopyConfig.from_mapping(cast(dict[str, Any] | None, wallet_copy_payload))
        self._runtime: WalletCopyRuntime | None = None
        self._thread: threading.Thread | None = None

        if self._config.enabled:
            self._runtime = WalletCopyRuntime(
                config=self._config,
                event_bus=self._bus,
            )

        self._bus.subscribe("TP_POSITION_CLOSE_RESULT", self._on_tp_close_result)

    def start(self) -> None:
        runtime = self._runtime
        if runtime is None:
            self._publish_status("DISABLED", "wallet_copy.enabled=false")
            return

        thread = self._thread
        if thread is not None and thread.is_alive():
            return

        self._thread = threading.Thread(target=self._run_loop, daemon=True, name="wallet-copy-runtime")
        self._thread.start()
        self._publish_status("RUNNING", "wallet copy runtime started")

    def stop(self) -> None:
        runtime = self._runtime
        thread = self._thread
        if runtime is None:
            state = "DISABLED" if not bool(self._config.enabled) else "STOPPED"
            self._publish_status(state, "wallet copy runtime not initialized")
            return
        if thread is None or not thread.is_alive():
            state = "DISABLED" if not bool(self._config.enabled) else "STOPPED"
            self._publish_status(state, "wallet copy runtime already stopped")
            return

        try:
            asyncio.run(runtime.stop())
        except Exception as exc:
            self._publish_log(f"wallet copy stop error: {exc}", level="warning")

        timeout_sec = max(5.0, float(self._config.monitor.poll_interval_sec) + 2.0)
        thread.join(timeout=timeout_sec)
        self._thread = None
        self._publish_status("STOPPED", "wallet copy runtime stopped")

    def _run_loop(self) -> None:
        runtime = self._runtime
        if runtime is None:
            return
        try:
            asyncio.run(runtime.run())
        except Exception as exc:
            self._publish_log(f"wallet copy runtime crashed: {exc}", level="error")
            self._publish_status("ERROR", str(exc))

    def toggle_enabled(self, enabled: bool, config_path: Path) -> None:
        """Persist wallet_copy.enabled to yaml then start/stop the runtime thread."""
        import yaml as _yaml
        path = Path(config_path)
        raw: dict[str, Any] = {}
        if path.exists():
            try:
                raw = _yaml.safe_load(path.read_text(encoding="utf-8")) or {}
            except Exception:
                raw = {}
        if not isinstance(raw, dict):
            raw = {}
        wc = raw.setdefault("wallet_copy", {})
        if not isinstance(wc, dict):
            wc = {}
            raw["wallet_copy"] = wc
        wc["enabled"] = bool(enabled)
        path.write_text(_yaml.dump(raw, allow_unicode=True, sort_keys=False), encoding="utf-8")
        self._config = WalletCopyConfig.from_mapping(cast(dict[str, Any] | None, wc))

        if bool(enabled):
            if self._runtime is None:
                self._runtime = WalletCopyRuntime(
                    config=self._config,
                    event_bus=self._bus,
                )
            self.start()
            return

        self.stop()
        self._runtime = None
        self._publish_status("DISABLED", "wallet copy runtime disabled")

    def query_wallets_page(self, query_payload: dict[str, Any]) -> dict[str, Any]:
        runtime = self._runtime
        if runtime is None:
            return {
                "items": [],
                "wallets": [],
                "total": 0,
                "page": 1,
                "page_size": 50,
                "has_more": False,
                "sort": list(query_payload.get("sort") or []),
                "filter": dict(query_payload.get("filter") or {"search": "", "preset": "all"}),
            }
        return runtime.query_wallets_page(query_payload)

    def query_positions_page(self, query_payload: dict[str, Any]) -> dict[str, Any]:
        runtime = self._runtime
        if runtime is None:
            return {
                "items": [],
                "positions": [],
                "total": 0,
                "page": 1,
                "page_size": 50,
                "has_more": False,
                "sort": list(query_payload.get("sort") or []),
                "filter": dict(query_payload.get("filter") or {"search": "", "preset": "all"}),
            }
        return runtime.query_positions_page(query_payload)

    def _on_tp_close_result(self, payload: Any) -> None:
        runtime = self._runtime
        if runtime is None or not isinstance(payload, dict):
            return
        runtime.enqueue_tp_close_result({str(k): v for k, v in payload.items()})

    def _publish_status(self, state: str, reason: str) -> None:
        self._bus.publish(
            "WALLET_COPY_RUNTIME_STATUS",
            {
                "state": str(state).upper(),
                "reason": str(reason),
                "enabled": bool(self._config.enabled),
            },
        )

    def _publish_log(self, message: str, *, level: str = "info") -> None:
        self._bus.publish(
            "LOG_LINE",
            {
                "scope": "wallet_copy",
                "source": "wallet_copy_runtime",
                "level": level,
                "message": message,
            },
        )
class _LiveIngestionScanBackend:
    def __init__(
        self,
        *,
        bus: AppEventBus,
        publisher: SQSPublisher,
        client: PolymarketClient | None = None,
        cycle_seconds: float,
    ) -> None:
        self._bus = bus
        self._publisher: SQSPublisher = publisher
        self._client: PolymarketClient | None = client
        self._cycle_seconds = max(float(cycle_seconds), 0.1)
        self._scan_enabled = False
        self._stop_event = threading.Event()
        self._wake_event = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        thread = self._thread
        if thread is not None and thread.is_alive():
            return
        self._stop_event.clear()
        self._wake_event.clear()
        self._thread = threading.Thread(
            target=self._loop,
            daemon=True,
            name="live-ingestion-scan-backend",
        )
        self._thread.start()

    def stop(self) -> None:
        self._scan_enabled = False
        self._stop_event.set()
        self._wake_event.set()
        thread = self._thread
        if thread is not None:
            thread.join(timeout=5)
        self._publish_live_status(engine_state="STOPPED", scan_state="STOPPED")

    def set_scan_enabled(self, enabled: bool) -> None:
        self._scan_enabled = bool(enabled)
        scan_state = "IDLE" if self._scan_enabled else "STOPPED"
        self._publish_live_status(engine_state="RUNNING", scan_state=scan_state)
        self._wake_event.set()

    def is_scan_enabled(self) -> bool:
        return bool(self._scan_enabled)

    def _loop(self) -> None:
        self._publish_live_status(engine_state="RUNNING", scan_state="STOPPED")
        while not self._stop_event.is_set():
            if not self._scan_enabled:
                self._wake_event.wait(timeout=0.25)
                self._wake_event.clear()
                continue
            try:
                from src.ingestion.worker import run_ingestion_cycle

                import asyncio

                asyncio.run(
                    run_ingestion_cycle(
                        publisher=self._publisher,
                        client=self._client,
                        event_bus=self._bus,
                    )
                )
            except Exception:
                self._publish_live_status(
                    engine_state="RUNNING",
                    scan_state="ERROR",
                    grok_status="ERROR",
                    gemini_status="ERROR",
                )
            self._wake_event.wait(timeout=self._cycle_seconds)
            self._wake_event.clear()

    def _publish_live_status(
        self,
        *,
        engine_state: str,
        scan_state: str,
        grok_status: str = "IDLE",
        gemini_status: str = "IDLE",
    ) -> None:
        self._bus.publish(
            "LIVE_STATUS",
            {
                "engine_state": engine_state,
                "scan_state": scan_state,
                "grok_status": grok_status,
                "gemini_status": gemini_status,
                "source": "ingestion.worker",
                "timestamp": utc_now().isoformat(),
            },
        )


class _MockDynamoReader:
    def get_open_positions(self) -> list[dict[str, object]]:
        return [
            {
                "market_id": "MKT-001",
                "side": "YES",
                "entry_price": 0.55,
                "size": 12.5,
                "pnl_unrealized": 2.4,
                "state": "OPEN",
                "opened_at": "2026-03-15T12:00:00+00:00",
            },
            {
                "market_id": "MKT-003",
                "side": "NO",
                "entry_price": 0.48,
                "size": 25.0,
                "pnl_unrealized": 0.1,
                "state": "OPEN",
                "opened_at": "2026-03-15T13:45:00+00:00",
            },
        ]

    def get_active_martingale_session(self) -> dict[str, object] | None:
        return {"step": 2, "max_steps": 5, "status": "ACTIVE", "strategy": "CLASSIC"}

    def get_account_balance_allowance(self) -> dict[str, object] | None:
        return {"account_balance": 1000.0, "account_allowance": 1000.0}


class _MockCLOBClient:
    """Dry-run CLOB client for MOCK_MODE — returns a successful cancel without hitting the API."""

    async def cancel_all(self) -> object:
        from src.execution.cancel_models import CancelAllResult

        return CancelAllResult(canceled=["mock-order-1"], not_canceled={}, success=True)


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


class _NullPublisher:
    def publish(self, _event: object) -> None:
        return None


def _build_models() -> tuple[DynamoReaderLike, AWSReaderLike]:
    if MOCK_MODE:
        return _MockDynamoReader(), _MockAWSReader()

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
        polygon_rpc_url=settings.polygon_rpc_url,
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

    from src.enrichment.data_gatherer import DataGatherer
    from src.enrichment.dual_signal_extractor import DualSignalExtractor
    from src.enrichment.enrichment_service import EnrichmentService
    from src.enrichment.grok_client import GrokClient
    from src.enrichment.provider_breaker_instances import build_circuit_breaker
    from src.enrichment.pytrends_adapter import PyTrendsAdapter
    from src.enrichment.serp_client import SerpApiClient
    from src.enrichment.signal_extractor import SignalExtractor
    from src.gui.models.control_proxy import ControlProxy
    from src.gui.models.open_orders_fetcher import OpenOrdersFetcher
    from src.gui.panels import btc_auto, control, hedge, iching, paper, pipeline, take_profit_positions, wallet_copy as wallet_copy_panel
    from src.hedge import (
        HedgeCalculator,
        HedgeExecutionService,
        HedgeResearchOrchestrator,
        HedgeResolver,
        QuickHedgeOrchestrator,
    )
    from src.iching.weighted_agents.market_lookup import PolymarketMarketLookup
    from src.iching.weighted_agents.runner import WeightedAgentsRunner
    from src.ingestion.polymarket_client import PolymarketClient
    from src.execution.clob_client import CLOBClient
    from src.execution.market_close_executor import MarketCloseExecutor
    from src.execution.order_heartbeat_service import OrderHeartbeatService
    from src.execution.order_builder import SignedOrderBuilder
    from src.execution.position_take_profit_service import PositionTakeProfitService
    from src.execution.position_sync_service import PositionSyncService
    from src.execution.positions_api_provider import PositionsApiProvider
    from src.execution.trades_reader import TradesReader
    from src.martingale.engine import MartingaleEngine
    from src.martingale.repository import MartingaleRepository
    from src.martingale.session_manager import MartingaleSessionManager
    from src.paper_trading.replay import MartingaleReplayEngine
    from src.paper_trading.repository import PaperRepository
    from src.paper_trading.resolver import PaperMarketResolver
    from src.paper_trading.runtime import PaperTradingRuntime
    from src.paper_trading.session import PaperSessionManager

    control_proxy = ControlProxy()
    control_config = control_proxy.get_control_config()
    hedge_runtime_payload = control_config.get("hedge") if isinstance(control_config, dict) else None
    wallet_copy_payload = control_config.get("wallet_copy") if isinstance(control_config, dict) else None

    shared_grok_client = None
    shared_gemini_client: GeminiTextClient | None = None
    iching_llm_client: GeminiTextClient | None = None
    shared_serp_client = None
    shared_provider_mesh = None
    shared_provider_circuit = build_circuit_breaker() if settings.provider_circuit_enabled else None
    shared_enrichment_service = None
    pytrends_adapter = None
    if not MOCK_MODE:
        shared_grok_client = GrokClient(
            api_key=settings.grok_api_key,
            base_url=settings.grok_base_url,
            timeout=settings.grok_timeout,
            max_retries=settings.grok_max_retries,
        )
        if settings.provider_mesh_enabled:
            shared_provider_mesh = _build_provider_mesh()
            if shared_provider_mesh is not None and shared_provider_mesh.has_gemini_pool():
                shared_gemini_client = shared_provider_mesh.build_gemini_client(cache_namespace="shared")
                iching_llm_client = shared_provider_mesh.build_gemini_client(cache_namespace="iching")
            if shared_provider_mesh is not None and shared_provider_mesh.has_serp_pool():
                shared_serp_client = shared_provider_mesh.build_serp_client()

        if shared_gemini_client is None:
            gemini_api_key = str(settings.gemini_text_api_key).strip()
            if gemini_api_key:
                # SIG/time-check/live verification/enrichment share the same rotating pool
                # so repeated manual runs do not pile onto only the first API key.
                shared_gemini_client = _build_rotating_gemini_client(
                    gemini_api_key,
                    str(settings.gemini_text_model),
                )
                iching_llm_client = _build_rotating_gemini_client(
                    gemini_api_key,
                    str(settings.gemini_text_model),
                )

        if shared_serp_client is None:
            shared_serp_client = SerpApiClient(
                api_key=settings.serpapi_api_key,
                max_results=settings.serpapi_max_results,
                timeout=settings.serpapi_timeout,
            )

        if shared_gemini_client is not None:
            pytrends_adapter = PyTrendsAdapter(
                alpha_api_key=settings.google_trends_alpha_api_key,
                alpha_bearer_token=settings.google_trends_alpha_bearer_token,
            )
            data_gatherer = DataGatherer(
                serp_client=shared_serp_client,
                grok_client=shared_grok_client,
                pytrends_adapter=pytrends_adapter,
                gemini_client=shared_gemini_client,
                grok_search_max_results=settings.grok_search_max_results,
                serp_min_results_for_primary=settings.serpapi_min_results_for_primary,
                serp_min_relevance_for_primary=settings.serpapi_min_relevance_for_primary,
                provider_circuit=shared_provider_circuit,
            )
            gemini_extractor = SignalExtractor(
                gemini_client=shared_gemini_client,
                provider_circuit=shared_provider_circuit,
            )
            extractor = DualSignalExtractor(
                gemini_extractor=gemini_extractor,
                grok_client=shared_grok_client,
                grok_search_max_results=settings.grok_search_max_results,
                provider_circuit=shared_provider_circuit,
            )
            shared_enrichment_service = EnrichmentService(
                data_gatherer=data_gatherer,
                extractor=extractor,
                publisher=cast(SQSPublisher, _NullPublisher()),
                table=None,
                event_bus=None,
                signal_cache_ttl_sec=settings.signal_cache_ttl_sec,
                enrichment_backoff_ttl_sec=settings.enrichment_backoff_ttl_sec,
                provider_circuit=shared_provider_circuit,
            )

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
    paper_scan_controller = _PaperProgramScanController(
        bus=bus,
        runtime=paper_runtime,
        resolver=paper_resolver,
    )
    live_scan_backend = None
    open_orders_fetcher = None
    live_open_position_counter = None
    position_sync_service = None
    heartbeat_service = None
    tp_position_service = None
    tp_trades_reader = None
    if not MOCK_MODE:
        open_orders_fetcher = OpenOrdersFetcher.from_runtime_settings(settings)
        if open_orders_fetcher is not None:
            live_open_position_counter = open_orders_fetcher.fetch_open_order_count
            tp_trades_reader = TradesReader.from_open_orders_fetcher(open_orders_fetcher)
            if not settings.paper_mode:
                martingale_manager = None
                if settings.martingale_enabled:
                    martingale_repo = MartingaleRepository(prefix=settings.dynamodb_table_prefix)
                    martingale_engine = MartingaleEngine()
                    martingale_manager = MartingaleSessionManager(
                        repo=martingale_repo,
                        engine=martingale_engine,
                        profile=str(settings.risk_profile),
                        source="live",
                    )
                position_sync_service = PositionSyncService(
                    open_orders_fetcher=open_orders_fetcher,
                    trades_reader=tp_trades_reader,
                    dynamo_reader=cast(DynamoReader, dynamo),
                    martingale_manager=martingale_manager,
                    poll_seconds=settings.position_sync_interval_sec,
                )
                heartbeat_client = CLOBClient(
                    host=settings.polymarket_host,
                    chain_id=settings.polymarket_chain_id,
                    private_key=settings.polymarket_private_key,
                    api_key=settings.polymarket_api_key,
                    api_secret=settings.polymarket_api_secret,
                    api_passphrase=settings.polymarket_api_passphrase,
                    funder_address=settings.polymarket_funder_address,
                    signature_type=settings.polymarket_signature_type,
                    dry_run=False,
                )
                heartbeat_service = OrderHeartbeatService(
                    clob_client=heartbeat_client,
                    interval_sec=5.0,
                )

            if tp_trades_reader is not None and not settings.paper_mode:
                tp_wallet_provider = PositionsApiProvider(
                    user_address=settings.polymarket_funder_address,
                    clob_host=settings.polymarket_host,
                    quote_stale_seconds=10.0,
                )
                tp_clob_client = CLOBClient(
                    host=settings.polymarket_host,
                    chain_id=settings.polymarket_chain_id,
                    private_key=settings.polymarket_private_key,
                    api_key=settings.polymarket_api_key,
                    api_secret=settings.polymarket_api_secret,
                    api_passphrase=settings.polymarket_api_passphrase,
                    funder_address=settings.polymarket_funder_address,
                    signature_type=settings.polymarket_signature_type,
                    dry_run=False,
                )
                tp_order_builder = SignedOrderBuilder(
                    host=settings.polymarket_host,
                    chain_id=settings.polymarket_chain_id,
                    private_key=settings.polymarket_private_key,
                    api_key=settings.polymarket_api_key,
                    api_secret=settings.polymarket_api_secret,
                    api_passphrase=settings.polymarket_api_passphrase,
                    signature_type=settings.polymarket_signature_type,
                    funder_address=settings.polymarket_funder_address,
                )
                tp_close_executor = MarketCloseExecutor(
                    clob_client=tp_clob_client,
                    order_builder=tp_order_builder,
                    event_bus=bus,
                    slippage_pct=float(settings.tp_pos_slippage_pct),
                    max_retries=int(settings.tp_pos_retry_max),
                    retry_backoff_sec=float(settings.tp_pos_retry_backoff_sec),
                )
                tp_position_service = PositionTakeProfitService(
                    wallet_provider=tp_wallet_provider,
                    close_executor=tp_close_executor,
                    event_bus=bus,
                    enabled=bool(settings.tp_pos_enabled),
                    target_pct=float(settings.tp_pos_target_pct),
                    slippage_pct=float(settings.tp_pos_slippage_pct),
                    scan_interval_sec=int(settings.tp_pos_scan_interval_sec),
                    retry_max=int(settings.tp_pos_retry_max),
                    retry_backoff_sec=float(settings.tp_pos_retry_backoff_sec),
                )
    iching_filter_instance = None
    if not MOCK_MODE and iching_llm_client is not None:
        from src.iching.filter import IChingFilter

        iching_filter_instance = IChingFilter(llm_client=iching_llm_client, bus=bus)
    if not MOCK_MODE:
        live_scan_backend = LiveTradingRuntime(
            bus=bus,
            tp_cancelling=tp_position_service.is_market_cancelling if tp_position_service is not None else None,
            iching_filter=iching_filter_instance,
            dynamo_reader=dynamo,
            open_position_counter=live_open_position_counter,
            poll_seconds=settings.paper_scan_interval_sec,
            market_limit=settings.paper_scan_market_limit,
            enrichment_service=shared_enrichment_service,
            execution_market_cooldown_ttl_sec=settings.execution_market_cooldown_ttl_sec,
            execution_transient_cooldown_ttl_sec=settings.execution_transient_cooldown_ttl_sec,
            provider_circuit=shared_provider_circuit,
        )
    live_scan_controller = _LiveProgramScanController(bus=bus, backend=live_scan_backend)
    wallet_copy_controller = _WalletCopyRuntimeController(
        bus=bus,
        wallet_copy_payload=cast(dict[str, object] | None, wallet_copy_payload),
    )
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
    paper_scan_controller.bootstrap()
    if position_sync_service is not None:
        position_sync_service.start()
    if heartbeat_service is not None:
        heartbeat_service.start()
    live_scan_controller.bootstrap()
    wallet_copy_controller.start()

    poller = BackgroundPoller(
        bus=bus,
        dynamo=dynamo,
        aws=aws,
        control=control_proxy,
        paper_repo=paper_repo,
        paper_mode=settings.paper_mode,
        open_orders_fetcher=open_orders_fetcher,
        interval=float(settings.live_orders_refresh_sec),
    )

    market_lookup = None
    time_checker = None
    live_bet_scanner = None
    if not MOCK_MODE:
        market_lookup = PolymarketMarketLookup(timeout=10.0)

    wa_runner: WeightedAgentsRunner | None = None
    if (
        shared_grok_client is not None
        and shared_gemini_client is not None
        and shared_serp_client is not None
    ):
        wa_runner = WeightedAgentsRunner(
            bus=bus,
            grok_client=shared_grok_client,
            gemini_client=shared_gemini_client,
            serp_client=shared_serp_client,
            pytrends_adapter=pytrends_adapter,
        )

    hedge_resolver = HedgeResolver(timeout=10.0)
    hedge_research_orchestrator = HedgeResearchOrchestrator(
        bus=bus,
        grok_client=shared_grok_client,
        gemini_client=shared_gemini_client,
        serp_client=shared_serp_client,
        runtime_config_payload=cast(dict[str, object] | None, hedge_runtime_payload),
        source_timeout_seconds=float(settings.hedge_source_timeout_seconds),
        judge_timeout_seconds=float(settings.hedge_judge_timeout_seconds),
    )
    hedge_clob_client = None
    hedge_order_builder = None
    if not MOCK_MODE:
        hedge_clob_client = CLOBClient(
            host=settings.polymarket_host,
            chain_id=settings.polymarket_chain_id,
            private_key=settings.polymarket_private_key,
            api_key=settings.polymarket_api_key,
            api_secret=settings.polymarket_api_secret,
            api_passphrase=settings.polymarket_api_passphrase,
            funder_address=settings.polymarket_funder_address,
            signature_type=settings.polymarket_signature_type,
            dry_run=False,
        )
        hedge_order_builder = SignedOrderBuilder(
            host=settings.polymarket_host,
            chain_id=settings.polymarket_chain_id,
            private_key=settings.polymarket_private_key,
            api_key=settings.polymarket_api_key,
            api_secret=settings.polymarket_api_secret,
            api_passphrase=settings.polymarket_api_passphrase,
            signature_type=settings.polymarket_signature_type,
            funder_address=settings.polymarket_funder_address,
        )
    hedge_metrics = None
    if not MOCK_MODE:
        try:
            from src.observability.metrics import MetricsPublisher

            hedge_metrics = MetricsPublisher()
        except Exception:
            hedge_metrics = None

    hedge_calculator = HedgeCalculator(
        clob_host=settings.polymarket_host,
        fee_client=hedge_clob_client,
        bus=bus,
        metrics_publisher=hedge_metrics,
        runtime_config_payload=cast(dict[str, object] | None, hedge_runtime_payload),
        slippage_reserve_pct=float(settings.tp_pos_slippage_pct),
    )
    hedge_execution_service = HedgeExecutionService(
        bus=bus,
        calculator=hedge_calculator,
        metrics_publisher=hedge_metrics,
        clob_client=hedge_clob_client,
        order_builder=hedge_order_builder,
        slippage_cap_pct=float(settings.tp_pos_slippage_pct),
    )
    hedge_quick_orchestrator = QuickHedgeOrchestrator(
        bus=bus,
        resolver=hedge_resolver,
        research=hedge_research_orchestrator,
        calculator=hedge_calculator,
        execution=hedge_execution_service,
    )

    PANEL_REGISTRY["control"] = control.ControlPanel(
        bus=bus,
        proxy=control_proxy,
        log_capture=log_capture,
        live_scan_controller=live_scan_controller,
        open_orders_fetcher=open_orders_fetcher,
    )
    PANEL_REGISTRY["pipeline"] = pipeline.PipelinePanel(bus=bus)
    PANEL_REGISTRY["tp"] = take_profit_positions.TakeProfitPositionsPanel(
        bus=bus,
        proxy=control_proxy,
        service=tp_position_service,
        time_checker=time_checker,
    )
    PANEL_REGISTRY["iching"] = iching.IChingPanel(
        bus=bus,
        gemini_client=iching_llm_client,
        grok_client=shared_grok_client,
        market_lookup=market_lookup,
        wa_runner=wa_runner,
    )
    PANEL_REGISTRY["btc_auto"] = btc_auto.BTCAutoPanel(
        bus=bus,
        clob_client=None if MOCK_MODE else CLOBClient(
            host=settings.polymarket_host,
            chain_id=settings.polymarket_chain_id,
            private_key=settings.polymarket_private_key,
            api_key=settings.polymarket_api_key,
            api_secret=settings.polymarket_api_secret,
            api_passphrase=settings.polymarket_api_passphrase,
            funder_address=settings.polymarket_funder_address,
            signature_type=settings.polymarket_signature_type,
            dry_run=False,
        ),
        proxy=control_proxy,
        tp_service=tp_position_service,
    )
    PANEL_REGISTRY["paper"] = paper.PaperPanel(
        bus=bus,
        repository=paper_repo,
        session_manager=paper_session_manager,
        replay_engine=paper_replay_engine,
        scan_controller=paper_scan_controller,
        enabled=settings.paper_mode,
    )
    PANEL_REGISTRY["hedge"] = hedge.HedgePanel(
        bus=bus,
        resolver=hedge_resolver,
        research_orchestrator=hedge_research_orchestrator,
        calculator=hedge_calculator,
        execution_service=hedge_execution_service,
        quick_orchestrator=hedge_quick_orchestrator,
        scanner=live_bet_scanner,
        time_checker=time_checker,
    )
    PANEL_REGISTRY["wallet_copy"] = wallet_copy_panel.WalletCopyPanel(
        bus=bus,
        controller=wallet_copy_controller,
        control_config_path=Path("control_config.yaml"),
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
        live_scan_controller.shutdown()
        wallet_copy_controller.stop()
        if tp_position_service is not None:
            tp_position_service.shutdown()
        if position_sync_service is not None:
            position_sync_service.stop()
        if heartbeat_service is not None:
            heartbeat_service.stop()
        if shared_provider_mesh is not None:
            try:
                asyncio.run(shared_provider_mesh.shutdown())
            except Exception:
                pass
        log_capture.uninstall()


if __name__ == "__main__":
    main()
