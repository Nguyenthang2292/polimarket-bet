from __future__ import annotations

import logging

from src.btc_auto.wallet_copy.models import WalletCopyConfig
from src.config import settings


def test_wallet_copy_config_resolves_dune_api_key_from_env_placeholder(monkeypatch) -> None:
    monkeypatch.setenv("DUNE_API_KEY", "resolved-key-123")
    cfg = WalletCopyConfig.from_mapping({"dune_api_key": "${DUNE_API_KEY}"})
    assert cfg.dune_api_key == "resolved-key-123"


def test_wallet_copy_config_falls_back_to_settings_when_placeholder_missing(monkeypatch) -> None:
    monkeypatch.delenv("DUNE_API_KEY", raising=False)
    monkeypatch.setattr(settings, "dune_api_key", "fallback-from-settings")
    cfg = WalletCopyConfig.from_mapping({"dune_api_key": "${DUNE_API_KEY}"})
    assert cfg.dune_api_key == "fallback-from-settings"


def test_wallet_copy_config_keeps_literal_dune_api_key() -> None:
    cfg = WalletCopyConfig.from_mapping({"dune_api_key": "literal-key-456"})
    assert cfg.dune_api_key == "literal-key-456"


def test_wallet_copy_config_parses_dune_query_ids_from_mapping() -> None:
    cfg = WalletCopyConfig.from_mapping(
        {
            "dune_query_id_top_traders": "7339503",
            "dune_query_id_wallet_trades": "7314427",
        }
    )
    assert cfg.dune_query_id_top_traders == 7339503
    assert cfg.dune_query_id_wallet_trades == 7314427


def test_wallet_copy_config_uses_polygon_rpc_url_from_mapping() -> None:
    cfg = WalletCopyConfig.from_mapping({"polygon_rpc_url": "https://polygon-rpc.com"})
    assert cfg.polygon_rpc_url == "https://polygon-rpc.com"


def test_wallet_copy_config_falls_back_polygon_rpc_url_default_when_empty(monkeypatch) -> None:
    monkeypatch.setattr(settings, "polygon_rpc_url", "")
    cfg = WalletCopyConfig.from_mapping({"polygon_rpc_url": "   "})
    assert cfg.polygon_rpc_url == "https://polygon-rpc.com"


def test_wallet_copy_config_defaults_mode_to_balanced() -> None:
    cfg = WalletCopyConfig.from_mapping({})
    assert cfg.mode == "balanced"


def test_wallet_copy_config_accepts_aggressive_mode() -> None:
    cfg = WalletCopyConfig.from_mapping({"mode": "aggressive"})
    assert cfg.mode == "aggressive"


def test_wallet_copy_config_invalid_mode_falls_back_with_warning(caplog) -> None:
    with caplog.at_level(logging.WARNING):
        cfg = WalletCopyConfig.from_mapping({"mode": "fast"})
    assert cfg.mode == "balanced"
    assert any("wallet_copy_mode_invalid_fallback" in rec.message for rec in caplog.records)
