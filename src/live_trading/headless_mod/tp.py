from __future__ import annotations

from typing import Any, Callable

from src.gui.event_bus import AppEventBus


def _build_tp_position_service(
    *,
    settings: Any,
    bus: AppEventBus,
    open_orders_fetcher: Any,
    resolve_take_profit_runtime_config: Callable[[], dict[str, bool | float | int]],
    enrichment_service: Any | None = None,
    bayesian_updater: Any | None = None,
) -> tuple[Any | None, Any | None]:
    if open_orders_fetcher is None:
        return None, None

    from src.execution.trades_reader import TradesReader

    tp_trades_reader = TradesReader.from_open_orders_fetcher(open_orders_fetcher)
    if tp_trades_reader is None:
        return None, None

    from src.execution.clob_client import CLOBClient
    from src.execution.close_coordinator import InMemoryPositionCloseCoordinator
    from src.execution.market_close_executor import MarketCloseExecutor
    from src.execution.order_builder import SignedOrderBuilder
    from src.execution.position_take_profit_service import PositionTakeProfitService
    from src.execution.positions_api_provider import PositionsApiProvider
    from src.live_trading.information_ledger import InformationTradeLedger
    from src.live_trading.revalidation_service import PositionThesisRevalidationService
    from src.pipeline.thesis_evaluator import CachedEntryThesisEvaluator

    tp_config = resolve_take_profit_runtime_config()
    polymarket_auth_address = str(settings.polymarket_funder_address or "").strip()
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
        funder_address=polymarket_auth_address,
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
        funder_address=polymarket_auth_address,
    )
    tp_close_executor = MarketCloseExecutor(
        clob_client=tp_clob_client,
        order_builder=tp_order_builder,
        event_bus=bus,
        slippage_pct=float(tp_config["slippage_pct"]),
        max_retries=int(tp_config["retry_max"]),
        retry_backoff_sec=float(tp_config["retry_backoff_sec"]),
    )
    
    close_coordinator = InMemoryPositionCloseCoordinator()
    
    tp_position_service = PositionTakeProfitService(
        wallet_provider=tp_wallet_provider,
        close_executor=tp_close_executor,
        event_bus=bus,
        close_coordinator=close_coordinator,
        enabled=bool(tp_config["enabled"]),
        target_pct=float(tp_config["target_pct"]),
        slippage_pct=float(tp_config["slippage_pct"]),
        scan_interval_sec=int(tp_config["scan_interval_sec"]),
        retry_max=int(tp_config["retry_max"]),
        retry_backoff_sec=float(tp_config["retry_backoff_sec"]),
    )
    tp_position_service.apply_config(tp_config)
    tp_position_service.set_scan_enabled(bool(tp_config["enabled"]))
    
    revalidation_service = None
    if settings.position_revalidation_enabled:
        db_path = str(getattr(settings, "information_ledger_path", "runtime/information_trade_ledger.sqlite3"))
        ledger = InformationTradeLedger(db_path)
        evaluator = CachedEntryThesisEvaluator(
            min_remaining_edge_pp=float(getattr(settings, "position_revalidation_min_remaining_edge_pp", 0.01)),
            reversal_buffer_pp=float(getattr(settings, "position_revalidation_reversal_buffer_pp", 0.01)),
            adverse_move_pp=float(getattr(settings, "position_revalidation_adverse_move_pp", 0.05)),
            min_remaining_ev=float(getattr(settings, "position_revalidation_min_remaining_ev", 0.0)),
        )

        revalidation_service = PositionThesisRevalidationService(
            ledger=ledger,
            evaluator=evaluator,
            position_provider=tp_wallet_provider,
            close_executor=tp_close_executor,
            close_coordinator=close_coordinator,
            poll_interval_sec=settings.position_revalidation_scan_interval_sec,
            min_age_sec=settings.position_revalidation_min_age_sec,
            max_per_cycle=settings.position_revalidation_max_per_cycle,
            min_recheck_sec=int(
                getattr(
                    settings,
                    "position_revalidation_min_recheck_sec",
                    getattr(settings, "position_revalidation_enrichment_cooldown_sec", 900),
                )
            ),
            require_complete_entry_snapshot=bool(
                getattr(settings, "position_revalidation_require_complete_entry_snapshot", True)
            ),
        )
        
    return tp_position_service, revalidation_service
