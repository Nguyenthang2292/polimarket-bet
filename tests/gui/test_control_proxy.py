from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from src.control.circuit_breaker import CircuitState
from src.gui.models.control_proxy import ControlProxy
from src.gui.models.config_store import DEFAULTS


def _settings_namespace() -> SimpleNamespace:
    return SimpleNamespace(
        risk_profile="AGGRESSIVE",
        dry_run=False,
        martingale_enabled=False,
        paper_mode=False,
        martingale_strategy="CLASSIC",
        sports_max_horizon_hours=24,
        live_orders_refresh_sec=5,
        maker_repost_timeout_sec=60,
        maker_reprice_ticks=2,
        iching_filter_enabled=False,
        tp_pos_enabled=False,
        tp_pos_target_pct=10.0,
        tp_pos_slippage_pct=2.0,
        tp_pos_scan_interval_sec=5,
        tp_pos_retry_max=3,
        tp_pos_retry_backoff_sec=1.0,
        tp_pos_fast_scan_interval_ms=250,
        tp_pos_degraded_alert_sec=60.0,
        tp_pos_allow_stale_quote_close=True,
    )


def _expected_persist_payload(settings_ns: SimpleNamespace) -> dict[str, object]:
    return {
        "risk_profile": settings_ns.risk_profile,
        "dry_run": settings_ns.dry_run,
        "martingale_enabled": settings_ns.martingale_enabled,
        "paper_mode": settings_ns.paper_mode,
        "martingale_strategy": settings_ns.martingale_strategy,
        "sports_max_horizon_hours": settings_ns.sports_max_horizon_hours,
        "live_orders_refresh_sec": settings_ns.live_orders_refresh_sec,
        "maker_repost_timeout_sec": settings_ns.maker_repost_timeout_sec,
        "maker_reprice_ticks": settings_ns.maker_reprice_ticks,
        "tp_pos_enabled": settings_ns.tp_pos_enabled,
        "tp_pos_target_pct": settings_ns.tp_pos_target_pct,
        "tp_pos_slippage_pct": settings_ns.tp_pos_slippage_pct,
        "tp_pos_scan_interval_sec": settings_ns.tp_pos_scan_interval_sec,
        "tp_pos_retry_max": settings_ns.tp_pos_retry_max,
        "tp_pos_retry_backoff_sec": settings_ns.tp_pos_retry_backoff_sec,
        "tp_pos_fast_scan_interval_ms": settings_ns.tp_pos_fast_scan_interval_ms,
        "tp_pos_degraded_alert_sec": settings_ns.tp_pos_degraded_alert_sec,
        "tp_pos_allow_stale_quote_close": settings_ns.tp_pos_allow_stale_quote_close,
    }


def test_activate_kill_switch() -> None:
    ks = MagicMock()
    store = MagicMock()
    store.load.return_value = dict(DEFAULTS)
    with patch("src.gui.models.control_proxy.settings", _settings_namespace()):
        proxy = ControlProxy(kill_switch=ks, config_store=store)
    proxy.activate_kill_switch()
    ks.activate.assert_called_once()


def test_kill_switch_status_active() -> None:
    ks = MagicMock()
    ks.is_active.return_value = True
    store = MagicMock()
    store.load.return_value = dict(DEFAULTS)
    with patch("src.gui.models.control_proxy.settings", _settings_namespace()):
        proxy = ControlProxy(kill_switch=ks, config_store=store)
    assert proxy.kill_switch_active() is True


def test_circuit_breaker_state() -> None:
    cb = MagicMock()
    cb.state = CircuitState.CLOSED
    cb.failure_threshold = 5
    cb._failures = 2
    store = MagicMock()
    store.load.return_value = dict(DEFAULTS)
    with patch("src.gui.models.control_proxy.settings", _settings_namespace()):
        proxy = ControlProxy(circuit_breaker=cb, config_store=store)
    state = proxy.circuit_breaker_state()
    assert state["state"] == "CLOSED"
    assert state["failures"] == 2
    assert state["threshold"] == 5


def test_reset_circuit_breaker() -> None:
    cb = MagicMock()
    store = MagicMock()
    store.load.return_value = dict(DEFAULTS)
    with patch("src.gui.models.control_proxy.settings", _settings_namespace()):
        proxy = ControlProxy(circuit_breaker=cb, config_store=store)
    proxy.reset_circuit_breaker()
    cb.record_success.assert_called_once()


def test_loads_persisted_config_on_init() -> None:
    store = MagicMock()
    store.load.return_value = {
        "risk_profile": "LIGHT",
        "dry_run": False,
        "martingale_enabled": True,
        "paper_mode": True,
        "martingale_strategy": "FIBONACCI",
        "sports_max_horizon_hours": 12,
        "live_orders_refresh_sec": 8,
        "maker_repost_timeout_sec": 90,
        "maker_reprice_ticks": 3,
    }
    settings_ns = _settings_namespace()

    with patch("src.gui.models.control_proxy.settings", settings_ns):
        ControlProxy(config_store=store)

    assert settings_ns.risk_profile == "LIGHT"
    assert settings_ns.dry_run is False
    assert settings_ns.martingale_enabled is True
    assert settings_ns.paper_mode is True
    assert settings_ns.martingale_strategy == "FIBONACCI"
    assert settings_ns.sports_max_horizon_hours == 12
    assert settings_ns.live_orders_refresh_sec == 8
    assert settings_ns.maker_repost_timeout_sec == 90
    assert settings_ns.maker_reprice_ticks == 3
    store.load.assert_called_once()


def test_load_persisted_dry_run_true_is_forced_off_and_rewritten() -> None:
    store = MagicMock()
    persisted = dict(DEFAULTS)
    persisted["dry_run"] = True
    store.load.return_value = persisted
    settings_ns = _settings_namespace()

    with patch("src.gui.models.control_proxy.settings", settings_ns):
        ControlProxy(config_store=store)

    assert settings_ns.dry_run is False
    store.save.assert_called_once_with(_expected_persist_payload(settings_ns))


def test_set_risk_profile() -> None:
    store = MagicMock()
    store.load.return_value = dict(DEFAULTS)
    settings_ns = _settings_namespace()

    with patch("src.gui.models.control_proxy.settings", settings_ns):
        proxy = ControlProxy(config_store=store)
        proxy.set_risk_profile("LIGHT")

    assert settings_ns.risk_profile == "LIGHT"
    store.save.assert_called_once_with(_expected_persist_payload(settings_ns))


def test_set_dry_run() -> None:
    store = MagicMock()
    store.load.return_value = dict(DEFAULTS)
    settings_ns = _settings_namespace()

    with patch("src.gui.models.control_proxy.settings", settings_ns):
        proxy = ControlProxy(config_store=store)
        proxy.set_dry_run(True)

    assert settings_ns.dry_run is False
    store.save.assert_called_once_with(_expected_persist_payload(settings_ns))


def test_set_martingale_enabled() -> None:
    store = MagicMock()
    store.load.return_value = dict(DEFAULTS)
    settings_ns = _settings_namespace()

    with patch("src.gui.models.control_proxy.settings", settings_ns):
        proxy = ControlProxy(config_store=store)
        proxy.set_martingale_enabled(True)

    assert settings_ns.martingale_enabled is True
    store.save.assert_called_once_with(_expected_persist_payload(settings_ns))


def test_set_martingale_strategy() -> None:
    store = MagicMock()
    store.load.return_value = dict(DEFAULTS)
    settings_ns = _settings_namespace()

    with patch("src.gui.models.control_proxy.settings", settings_ns):
        proxy = ControlProxy(config_store=store)
        proxy.set_martingale_strategy("FIBONACCI")

    assert settings_ns.martingale_strategy == "FIBONACCI"
    store.save.assert_called_once_with(_expected_persist_payload(settings_ns))


def test_set_paper_mode() -> None:
    store = MagicMock()
    store.load.return_value = dict(DEFAULTS)
    settings_ns = _settings_namespace()

    with patch("src.gui.models.control_proxy.settings", settings_ns):
        proxy = ControlProxy(config_store=store)
        proxy.set_paper_mode(True)

    assert settings_ns.paper_mode is True
    store.save.assert_called_once_with(_expected_persist_payload(settings_ns))


def test_set_sports_max_horizon_hours() -> None:
    store = MagicMock()
    store.load.return_value = dict(DEFAULTS)
    settings_ns = _settings_namespace()

    with patch("src.gui.models.control_proxy.settings", settings_ns):
        proxy = ControlProxy(config_store=store)
        proxy.set_sports_max_horizon_hours(48)

    assert settings_ns.sports_max_horizon_hours == 48
    store.save.assert_called_once_with(_expected_persist_payload(settings_ns))


def test_set_live_orders_refresh_sec_clamps_to_minimum() -> None:
    store = MagicMock()
    store.load.return_value = dict(DEFAULTS)
    settings_ns = _settings_namespace()

    with patch("src.gui.models.control_proxy.settings", settings_ns):
        proxy = ControlProxy(config_store=store)
        proxy.set_live_orders_refresh_sec(0)

    assert settings_ns.live_orders_refresh_sec == 1
    store.save.assert_called_once_with(_expected_persist_payload(settings_ns))


def test_set_maker_repost_timeout_sec() -> None:
    store = MagicMock()
    store.load.return_value = dict(DEFAULTS)
    settings_ns = _settings_namespace()

    with patch("src.gui.models.control_proxy.settings", settings_ns):
        proxy = ControlProxy(config_store=store)
        proxy.set_maker_repost_timeout_sec(120)

    assert settings_ns.maker_repost_timeout_sec == 120
    store.save.assert_called_once_with(_expected_persist_payload(settings_ns))


def test_set_maker_reprice_ticks() -> None:
    store = MagicMock()
    store.load.return_value = dict(DEFAULTS)
    settings_ns = _settings_namespace()

    with patch("src.gui.models.control_proxy.settings", settings_ns):
        proxy = ControlProxy(config_store=store)
        proxy.set_maker_reprice_ticks(4)

    assert settings_ns.maker_reprice_ticks == 4
    store.save.assert_called_once_with(_expected_persist_payload(settings_ns))


def test_set_iching_filter_enabled_is_in_memory_only() -> None:
    store = MagicMock()
    store.load.return_value = dict(DEFAULTS)
    settings_ns = _settings_namespace()

    with patch("src.gui.models.control_proxy.settings", settings_ns):
        proxy = ControlProxy(config_store=store)
        store.save.reset_mock()
        proxy.set_iching_filter_enabled(True)

    assert settings_ns.iching_filter_enabled is True
    store.save.assert_not_called()


def test_set_tp_pos_enabled_persists() -> None:
    store = MagicMock()
    store.load.return_value = dict(DEFAULTS)
    settings_ns = _settings_namespace()

    with patch("src.gui.models.control_proxy.settings", settings_ns):
        proxy = ControlProxy(config_store=store)
        store.save.reset_mock()
        proxy.set_tp_pos_enabled(True)

    assert settings_ns.tp_pos_enabled is True
    store.save.assert_called_once_with(_expected_persist_payload(settings_ns))


def test_set_tp_pos_target_pct_persists() -> None:
    store = MagicMock()
    store.load.return_value = dict(DEFAULTS)
    settings_ns = _settings_namespace()

    with patch("src.gui.models.control_proxy.settings", settings_ns):
        proxy = ControlProxy(config_store=store)
        store.save.reset_mock()
        proxy.set_tp_pos_target_pct(12.5)

    assert settings_ns.tp_pos_target_pct == 12.5
    store.save.assert_called_once_with(_expected_persist_payload(settings_ns))


def test_get_take_profit_positions_config_reads_settings() -> None:
    store = MagicMock()
    store.load.return_value = {
        **dict(DEFAULTS),
        "tp_pos_enabled": True,
        "tp_pos_target_pct": 7.5,
        "tp_pos_slippage_pct": 1.25,
        "tp_pos_scan_interval_sec": 9,
        "tp_pos_retry_max": 5,
        "tp_pos_retry_backoff_sec": 2.25,
    }
    settings_ns = _settings_namespace()

    with patch("src.gui.models.control_proxy.settings", settings_ns):
        proxy = ControlProxy(config_store=store)
        state = proxy.get_take_profit_positions_config()

    assert state == {
        "tp_pos_enabled": True,
        "tp_pos_target_pct": 7.5,
        "tp_pos_slippage_pct": 1.25,
        "tp_pos_scan_interval_sec": 9,
        "tp_pos_retry_max": 5,
        "tp_pos_retry_backoff_sec": 2.25,
        "tp_pos_fast_scan_interval_ms": 250,
        "tp_pos_degraded_alert_sec": 60.0,
        "tp_pos_allow_stale_quote_close": True,
    }
