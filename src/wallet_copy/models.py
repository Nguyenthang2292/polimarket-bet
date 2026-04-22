from __future__ import annotations

import os
import logging
from dataclasses import dataclass, field
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from typing import Any, Literal

from src.config import settings

LOGGER = logging.getLogger(__name__)

WalletCopyMode = Literal["balanced", "aggressive"]


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _coerce_bool(value: Any, default: bool) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    if isinstance(value, str):
        normalized = value.strip().lower()
        if normalized in {"1", "true", "yes", "on"}:
            return True
        if normalized in {"0", "false", "no", "off"}:
            return False
    return bool(default)


def _coerce_int(value: Any, default: int, minimum: int) -> int:
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        parsed = int(default)
    return max(parsed, minimum)


def _coerce_float(value: Any, default: float, minimum: float) -> float:
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        parsed = float(default)
    return max(parsed, minimum)


def _as_mapping(value: Any) -> dict[str, Any]:
    if not isinstance(value, dict):
        return {}
    return {str(key): inner for key, inner in value.items()}


def _resolve_env_placeholder(value: Any, *, fallback: str = "") -> str:
    raw = str(value or "").strip()
    if not raw:
        return str(fallback or "").strip()
    if raw.startswith("${") and raw.endswith("}"):
        env_name = raw[2:-1].strip()
        if env_name:
            resolved = str(os.getenv(env_name, "")).strip()
            if resolved:
                return resolved
        return str(fallback or "").strip()
    return raw


def _coerce_mode(value: Any, default: WalletCopyMode = "balanced") -> WalletCopyMode:
    raw = str(value or "").strip().lower()
    if raw in {"balanced", "aggressive"}:
        return raw  # type: ignore[return-value]
    if raw:
        LOGGER.warning(
            "wallet_copy_mode_invalid_fallback",
            extra={"provided_mode": raw, "fallback_mode": default},
        )
    return default


@dataclass(slots=True)
class WalletProfile:
    address: str
    display_name: str | None = None

    win_rate: float = 0.0
    roi_90d: float = 0.0
    roi_30d: float = 0.0
    roi_7d: float = 0.0
    total_trades: int = 0
    avg_position_size_usdc: float = 0.0
    sharpe_ratio: float = 0.0
    market_diversity: int = 0
    avg_hold_duration_hours: float = 0.0

    first_seen_at: datetime = field(default_factory=utc_now)
    last_active_at: datetime = field(default_factory=utc_now)
    score: float = 0.0
    is_tracked: str = "FALSE"
    is_disqualified: bool = False
    disqualify_reason: str | None = None
    data_source: Literal["dune", "clob"] = "dune"


@dataclass(slots=True)
class WalletTrade:
    id: str
    wallet_address: str
    market_id: str
    side: Literal["YES", "NO"]
    entry_price: float
    exit_price: float | None
    size: float
    stake_usdc: float
    outcome: Literal["WIN", "LOSS", "OPEN"]
    pnl_usdc: float | None
    opened_at: datetime
    closed_at: datetime | None
    data_source: Literal["dune", "clob_api"]


@dataclass(slots=True)
class CopyPosition:
    id: str
    source_wallet: str
    source_trade_id: str
    market_id: str
    side: Literal["YES", "NO"]

    source_stake_usdc: float
    our_stake_usdc: float
    copy_ratio: float

    order_id: str
    entry_price: float
    fill_price: float | None = None
    status: Literal["PENDING", "FILLED", "CANCELLED", "CLOSED"] = "PENDING"

    opened_at: datetime = field(default_factory=utc_now)
    closed_at: datetime | None = None
    pnl_usdc: float | None = None


@dataclass(slots=True)
class NewPositionEvent:
    wallet_address: str
    market_id: str
    token_id: str
    side: Literal["YES", "NO"]
    size_usdc: float
    entry_price: float
    detected_at: datetime
    wallet_score: float
    resolve_time: datetime | None = None


@dataclass(slots=True)
class WalletCopyScannerConfig:
    top_wallet_limit: int = 500
    track_top_n: int = 10
    rescan_interval_hours: int = 24
    min_score_to_track: float = 70.0


@dataclass(slots=True)
class WalletCopyMonitorConfig:
    poll_interval_sec: int = 30
    min_source_position_usdc: float = 500.0


@dataclass(slots=True)
class WalletCopySignalConfig:
    min_liquidity_usdc: float = 5000.0
    min_hours_to_resolution: float = 4.0
    max_price_drift_pct: float = 5.0
    dedup_window_minutes: int = 60


@dataclass(slots=True)
class WalletCopySizingConfig:
    base_copy_ratio: float = 0.05
    max_copy_ratio: float = 0.15
    max_single_bet_usdc: float = 30.0
    min_bet_usdc: float = 1.0


@dataclass(slots=True)
class WalletCopyExitConfig:
    take_profit_pct: float = 130.0
    stop_loss_pct: float = 40.0
    unresolved_grace_sec: int = 3600


@dataclass(slots=True)
class BtcaLikeConfig:
    polymarket_host: str
    polymarket_chain_id: int
    polymarket_private_key: str
    polymarket_funder_address: str
    polymarket_api_key: str
    polymarket_api_secret: str
    polymarket_api_passphrase: str

    max_single_bet_usdc: float
    min_bet_usdc: float = 1.0

    dry_run: bool = False
    order_type: str = "limit"
    tick_size_default: float = 0.01

    dynamodb_table_prefix: str = "copy-trade"


@dataclass(slots=True)
class WalletCopyConfig:
    enabled: bool = False
    mode: WalletCopyMode = "balanced"
    bankroll_usdc: float = 300.0
    polygon_rpc_url: str = "https://polygon-rpc.com"
    dynamodb_table_prefix: str = "copy-trade"

    dune_api_key: str = ""
    dune_query_id_top_traders: int = 0
    dune_query_id_wallet_trades: int = 0

    dry_run: bool = True

    scanner: WalletCopyScannerConfig = field(default_factory=WalletCopyScannerConfig)
    monitor: WalletCopyMonitorConfig = field(default_factory=WalletCopyMonitorConfig)
    signal: WalletCopySignalConfig = field(default_factory=WalletCopySignalConfig)
    sizing: WalletCopySizingConfig = field(default_factory=WalletCopySizingConfig)
    exit: WalletCopyExitConfig = field(default_factory=WalletCopyExitConfig)

    @classmethod
    def from_mapping(cls, raw: dict[str, Any] | None) -> WalletCopyConfig:
        payload = raw or {}
        scanner_raw = _as_mapping(payload.get("scanner"))
        monitor_raw = _as_mapping(payload.get("monitor"))
        signal_raw = _as_mapping(payload.get("signal"))
        sizing_raw = _as_mapping(payload.get("sizing"))
        exit_raw = _as_mapping(payload.get("exit"))

        base_ratio = _coerce_float(sizing_raw.get("base_copy_ratio"), 0.05, 0.0)
        max_ratio = _coerce_float(sizing_raw.get("max_copy_ratio"), 0.15, 0.0)
        if max_ratio < base_ratio:
            max_ratio = base_ratio

        monitor_poll = _coerce_int(monitor_raw.get("poll_interval_sec"), 30, 5)
        track_top_n = _coerce_int(scanner_raw.get("track_top_n"), 10, 1)
        top_wallet_limit = _coerce_int(scanner_raw.get("top_wallet_limit"), 500, 1)
        if track_top_n > top_wallet_limit:
            track_top_n = top_wallet_limit

        config = cls(
            enabled=_coerce_bool(payload.get("enabled"), False),
            mode=_coerce_mode(payload.get("mode"), "balanced"),
            bankroll_usdc=_coerce_float(payload.get("bankroll_usdc"), 300.0, 1.0),
            polygon_rpc_url=(
                str(
                    payload.get(
                        "polygon_rpc_url",
                        getattr(settings, "polygon_rpc_url", "https://polygon-rpc.com"),
                    )
                ).strip()
                or "https://polygon-rpc.com"
            ),
            dynamodb_table_prefix=str(payload.get("dynamodb_table_prefix", "copy-trade")).strip()
            or "copy-trade",
            dune_api_key=_resolve_env_placeholder(
                payload.get("dune_api_key"),
                fallback=str(getattr(settings, "dune_api_key", "") or ""),
            ),
            dune_query_id_top_traders=_coerce_int(payload.get("dune_query_id_top_traders"), 0, 0),
            dune_query_id_wallet_trades=_coerce_int(payload.get("dune_query_id_wallet_trades"), 0, 0),
            dry_run=_coerce_bool(payload.get("dry_run"), True),
            scanner=WalletCopyScannerConfig(
                top_wallet_limit=top_wallet_limit,
                track_top_n=track_top_n,
                rescan_interval_hours=_coerce_int(scanner_raw.get("rescan_interval_hours"), 24, 1),
                min_score_to_track=_coerce_float(scanner_raw.get("min_score_to_track"), 70.0, 0.0),
            ),
            monitor=WalletCopyMonitorConfig(
                poll_interval_sec=monitor_poll,
                min_source_position_usdc=_coerce_float(
                    monitor_raw.get("min_source_position_usdc"),
                    500.0,
                    0.0,
                ),
            ),
            signal=WalletCopySignalConfig(
                min_liquidity_usdc=_coerce_float(signal_raw.get("min_liquidity_usdc"), 5000.0, 0.0),
                min_hours_to_resolution=_coerce_float(
                    signal_raw.get("min_hours_to_resolution"),
                    4.0,
                    0.0,
                ),
                max_price_drift_pct=_coerce_float(signal_raw.get("max_price_drift_pct"), 5.0, 0.0),
                dedup_window_minutes=_coerce_int(signal_raw.get("dedup_window_minutes"), 60, 0),
            ),
            sizing=WalletCopySizingConfig(
                base_copy_ratio=base_ratio,
                max_copy_ratio=max_ratio,
                max_single_bet_usdc=_coerce_float(sizing_raw.get("max_single_bet_usdc"), 30.0, 1.0),
                min_bet_usdc=_coerce_float(sizing_raw.get("min_bet_usdc"), 1.0, 0.1),
            ),
            exit=WalletCopyExitConfig(
                take_profit_pct=_coerce_float(exit_raw.get("take_profit_pct"), 130.0, 0.1),
                stop_loss_pct=_coerce_float(exit_raw.get("stop_loss_pct"), 40.0, 0.1),
                unresolved_grace_sec=_coerce_int(exit_raw.get("unresolved_grace_sec"), 3600, 0),
            ),
        )
        return config

    def to_btca_like_config(self) -> BtcaLikeConfig:
        return BtcaLikeConfig(
            polymarket_host=str(getattr(settings, "polymarket_host", "")).strip(),
            polymarket_chain_id=int(getattr(settings, "polymarket_chain_id", 137)),
            polymarket_private_key=str(getattr(settings, "polymarket_private_key", "")).strip(),
            polymarket_funder_address=str(getattr(settings, "polymarket_funder_address", "")).strip(),
            polymarket_api_key=str(getattr(settings, "polymarket_api_key", "")).strip(),
            polymarket_api_secret=str(getattr(settings, "polymarket_api_secret", "")).strip(),
            polymarket_api_passphrase=str(getattr(settings, "polymarket_api_passphrase", "")).strip(),
            max_single_bet_usdc=float(self.sizing.max_single_bet_usdc),
            min_bet_usdc=float(self.sizing.min_bet_usdc),
            dry_run=bool(self.dry_run),
            order_type="limit",
            tick_size_default=0.01,
            dynamodb_table_prefix=self.dynamodb_table_prefix,
        )

    def next_daily_rescan_at(self, *, now: datetime | None = None) -> datetime:
        current = now or utc_now()
        return current + timedelta(hours=float(self.scanner.rescan_interval_hours))


def apply_aggressive_preset(config: WalletCopyConfig) -> WalletCopyConfig:
    """Apply aggressive gate preset while preserving sizing/exit/dune settings."""
    return replace(
        config,
        mode="aggressive",
        scanner=replace(
            config.scanner,
            min_score_to_track=55.0,
            track_top_n=100,
        ),
        monitor=replace(
            config.monitor,
            min_source_position_usdc=200.0,
        ),
        signal=replace(
            config.signal,
            min_liquidity_usdc=2000.0,
            min_hours_to_resolution=2.0,
            max_price_drift_pct=10.0,
            dedup_window_minutes=30,
        ),
    )
