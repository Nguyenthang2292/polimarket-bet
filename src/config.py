from enum import Enum
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict  # type: ignore[import-not-found]

# Resolve to project root .env regardless of working directory
_ENV_FILE = Path(__file__).parent.parent / ".env"


class RiskProfile(str, Enum):
    LIGHT = "light"
    BALANCED = "balanced"
    AGGRESSIVE = "aggressive"


class SizingMode(str, Enum):
    PERCENT = "percent"
    KELLY = "kelly"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=str(_ENV_FILE), extra="ignore")

    # Polymarket
    polymarket_host: str = "https://clob.polymarket.com"
    polymarket_chain_id: int = 137
    polymarket_private_key: str
    polymarket_funder_address: str
    polymarket_signature_type: int = 2
    polymarket_api_key: str
    polymarket_api_secret: str
    polymarket_api_passphrase: str

    # Grok
    grok_api_key: str
    grok_base_url: str = "https://api.x.ai"
    grok_timeout: float = 15.0
    grok_max_retries: int = 3
    grok_search_max_results: int = 20

    # SerpAPI
    serpapi_api_key: str = ""
    serpapi_api_keys: str = ""
    serpapi_max_results: int = 10
    serpapi_timeout: float = 10.0
    serpapi_min_results_for_primary: int = 3
    serpapi_min_relevance_for_primary: float = 0.12

    # DeepSeek primary LLM
    deepseek_api_key: str = ""
    deepseek_api_keys: str = ""
    deepseek_base_url: str = "https://api.deepseek.com"
    deepseek_text_model: str = "auto"
    deepseek_flash_model: str = "deepseek-v4-flash"
    deepseek_pro_model: str = "deepseek-v4-pro"
    deepseek_timeout: float = 70.0

    # Gemini text fallback
    gemini_text_api_key: str = ""
    gemini_text_api_keys: str = ""
    gemini_text_model: str = "auto"
    google_trends_alpha_api_key: str = ""
    google_trends_alpha_bearer_token: str = ""

    # Provider Mesh (Serp + Gemini fail-open)
    provider_mesh_enabled: bool = False
    provider_hedging_enabled: bool = True
    provider_mesh_global_deadline_ms: int = 20_000
    provider_mesh_headroom_ms: int = 2_000
    provider_mesh_stage_serp_timeout_ms: int = 7_000
    provider_mesh_stage_gemini_timeout_ms: int = 9_000
    provider_mesh_serp_attempt1_timeout_ms: int = 3_000
    provider_mesh_serp_attempt2_timeout_ms: int = 2_000
    provider_mesh_gemini_attempt1_timeout_ms: int = 4_000
    provider_mesh_gemini_attempt2_timeout_ms: int = 3_000
    provider_mesh_serp_hedge_delay_ms: int = 350
    provider_mesh_gemini_hedge_delay_ms: int = 500
    provider_mesh_cache_serp_ttl_sec: int = 60
    provider_mesh_cache_serp_stale_if_error_sec: int = 120
    provider_mesh_cache_gemini_ttl_sec: int = 45
    provider_mesh_cache_gemini_stale_if_error_sec: int = 90
    provider_mesh_breaker_timeout_threshold: int = 5
    provider_mesh_breaker_fail_rate_threshold: float = 0.35
    provider_mesh_breaker_min_requests: int = 8
    provider_mesh_breaker_window_seconds: int = 30
    provider_mesh_breaker_open_cooldown_seconds: int = 20
    provider_mesh_breaker_half_open_probe_requests: int = 2

    # Provider API Circuit Breaker (for account-wide failures like quota/billing/auth)
    provider_operator_circuit_ttl_sec: float = 900.0
    provider_transient_circuit_ttl_sec: float = 120.0
    provider_circuit_alert_ttl_sec: float = 900.0
    grok_disable_on_operator_error: bool = True
    gemini_disable_on_operator_error: bool = True
    skip_new_enrichment_when_open_orders: bool = True
    gemini_search_timeout_sec: float = 150.0
    grok_fallback_timeout_sec: float = 150.0

    # Backward-compatible legacy flags
    provider_circuit_enabled: bool = True
    provider_circuit_grok_operator_ttl_sec: float = 900.0
    provider_circuit_gemini_operator_ttl_sec: float = 900.0
    provider_circuit_serp_operator_ttl_sec: float = 900.0
    provider_circuit_transient_ttl_sec: float = 0.0
    provider_circuit_open_order_gate_enabled: bool = True

    # Sportradar (true live state verification for Find Live Bets)
    sportradar_api_key: str = ""
    sportradar_access_level: str = "trial"
    sportradar_language: str = "en"
    sportradar_timeout: float = 10.0

    # AWS
    aws_region: str = "ap-southeast-1"
    aws_secrets_manager_prefix: str = "polymarket-bot"
    ecs_cluster: str = ""

    # Runtime
    env: str = "dev"
    log_level: str = "info"
    dry_run: bool = False
    risk_profile: RiskProfile = RiskProfile.AGGRESSIVE
    sizing_mode: SizingMode = SizingMode.PERCENT
    confidence_threshold: float = 0.60
    edge_score_gate: float = 0.035
    min_trade_liquidity: float = 10_000.0
    sports_start_window_hours: float = 2.0
    sports_max_elapsed_fraction: float = 1.0 / 3
    sports_max_horizon_hours: int = 3
    sports_require_game_start_time: bool = True
    sports_max_event_duration_hours: float = 12.0
    live_orders_refresh_sec: int = 5
    maker_repost_timeout_sec: int = 60
    maker_reprice_ticks: int = 2
    nash_equilibrium_enabled: bool = True
    nash_finance_maker_target: float = 0.70
    nash_sports_maker_target: float = 0.65
    nash_entertainment_maker_target: float = 0.60
    nash_other_maker_target: float = 0.65
    nash_min_maker_target: float = 0.55
    nash_max_maker_target: float = 0.80
    nash_window_size: int = 100
    nash_default_category: str = "sports"
    nash_min_window_observations: int = 10
    nash_rational_liquidity_floor: float = 50_000.0
    nash_rational_spread_ceiling: float = 0.03
    nash_emotional_liquidity_ceiling: float = 20_000.0
    nash_emotional_spread_floor: float = 0.07
    nash_regime_adjustment_pp: float = 0.05
    nash_contrarian_min_market_gap: float = 0.10
    nash_contrarian_exceptional_edge: float = 0.12
    nash_taker_min_edge: float = 0.08
    nash_taker_min_confidence: float = 0.70
    nash_taker_max_spread: float = 0.05
    nash_taker_min_ev_after_price: float = 0.02
    tp_pos_enabled: bool = False
    tp_pos_target_pct: float = 120.0
    tp_pos_slippage_pct: float = 2.0
    tp_pos_scan_interval_sec: int = 5
    tp_pos_retry_max: int = 3
    tp_pos_retry_backoff_sec: float = 1.0
    tp_pos_fast_scan_interval_ms: int = 250
    tp_pos_degraded_alert_sec: float = 60.0
    tp_pos_allow_stale_quote_close: bool = True
    hedge_source_timeout_seconds: float = 120.0
    hedge_judge_timeout_seconds: float = 60.0

    # Information Gate
    information_gate_enabled: bool = False
    information_min_kl_bits: float = 0.05
    information_max_kl_bits: float = 0.30
    information_min_entropy_bits: float = 0.20
    information_max_entropy_bits: float = 0.98
    information_require_ev_positive: bool = True
    information_prob_clip_min: float = 0.01
    information_prob_clip_max: float = 0.99

    # Information Ledger
    information_ledger_enabled: bool = False
    information_ledger_path: str = "runtime/information_trade_ledger.sqlite3"
    information_settlement_reconcile_interval_sec: int = 300
    information_settlement_max_records_per_cycle: int = 100

    # Position Thesis Revalidation
    position_revalidation_enabled: bool = False
    position_revalidation_min_age_sec: int = 1800
    position_revalidation_scan_interval_sec: int = 60
    position_revalidation_max_per_cycle: int = 5
    position_revalidation_min_recheck_sec: int = 900
    position_revalidation_enrichment_cooldown_sec: int = 900
    position_revalidation_require_tracked_entry: bool = True
    position_revalidation_require_complete_entry_snapshot: bool = True
    position_revalidation_min_pnl_usdc: float = 0.05
    position_revalidation_min_pnl_pct: float = 0.25
    position_revalidation_slippage_reserve_pct: float = 2.0
    position_revalidation_allow_stale_quote_close: bool = False
    position_revalidation_min_remaining_edge_pp: float = 0.01
    position_revalidation_reversal_buffer_pp: float = 0.01
    position_revalidation_adverse_move_pp: float = 0.05
    position_revalidation_min_remaining_ev: float = 0.0
    position_revalidation_close_reason: str = "thesis_revalidation_failed_profit_exit"
    position_revalidation_shadow_only: bool = False

    # Prefilter / Fast Scan (Tier 1)
    fast_scan_enabled: bool = False
    fast_scan_interval_sec: int = 60
    fast_scan_flag_threshold: float = 0.40
    fast_scan_urgent_threshold: float = 0.70
    fast_scan_snapshot_window: int = 10
    fast_scan_price_delta_weight: float = 0.35
    fast_scan_volume_spike_weight: float = 0.30
    fast_scan_event_proximity_weight: float = 0.20
    fast_scan_spread_compression_weight: float = 0.15
    fast_scan_price_delta_ceiling: float = 0.10
    fast_scan_volume_spike_factor: float = 1.0
    fast_scan_min_liquidity: float = 10_000.0

    # Order size hard cap (absolute USDC ceiling per trade, 0 = disabled)
    order_max_usdc: float = 500.0

    # Direction B: Event Countdown Prioritization
    countdown_priority_enabled: bool = True
    countdown_priority_weight: float = 0.60
    countdown_imminent_minutes: float = 30.0
    countdown_approaching_minutes: float = 60.0
    countdown_upcoming_minutes: float = 120.0

    # Martingale
    martingale_strategy: str = "CLASSIC"
    martingale_max_steps_light: int = 3
    martingale_max_steps_balanced: int = 5
    martingale_max_steps_aggressive: int = 8
    martingale_max_exposure_pct_light: float = 5.0
    martingale_max_exposure_pct_balanced: float = 10.0
    martingale_max_exposure_pct_aggressive: float = 20.0
    martingale_enabled: bool = False

    # Paper Trading
    paper_mode: bool = False
    paper_starting_bankroll: float = 1000.0
    scan_interval_sec: int = 30
    scan_market_limit: int = 30
    signal_cache_ttl_sec: float = 300.0
    enrichment_backoff_ttl_sec: float = 120.0
    gemini_search_cache_ttl_sec: float = 1800.0
    execution_market_cooldown_ttl_sec: float = 300.0
    execution_transient_cooldown_ttl_sec: float = 60.0
    paper_snapshot_interval_sec: int = 300
    paper_data_ttl_days: int = 90
    iching_filter_enabled: bool = True
    signal_api_lock_enabled: bool = True
    max_concurrent_live_orders: int = 5
    position_sync_interval_sec: int = 60

    # DynamoDB
    dynamodb_table_prefix: str = "polymarket-bot"
    dynamodb_endpoint_url: str = ""

    # Dune Analytics
    dune_api_key: str = ""

    # SQS
    sqs_market_candidates_url: str = ""
    sqs_enriched_signals_url: str = ""
    sqs_trade_decisions_url: str = ""
    sqs_execution_results_url: str = ""

    # Blockchain RPC
    polygon_rpc_url: str = "https://polygon.drpc.org,https://polygon-bor-rpc.publicnode.com"


settings = Settings()  # type: ignore[call-arg]

