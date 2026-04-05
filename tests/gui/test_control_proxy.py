from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from src.control.circuit_breaker import CircuitState
from src.gui.models.control_proxy import ControlProxy
from src.gui.models.config_store import DEFAULTS


def _settings_namespace() -> SimpleNamespace:
    return SimpleNamespace(
        risk_profile="AGGRESSIVE",
        dry_run=True,
        martingale_enabled=False,
        paper_mode=False,
        martingale_strategy="CLASSIC",
        sports_max_horizon_hours=24,
        live_orders_refresh_sec=5,
        maker_repost_timeout_sec=60,
        maker_reprice_ticks=2,
        iching_filter_enabled=False,
    )


class _DummyTakeProfitMonitor:
    def __init__(self) -> None:
        self.enabled = False
        self.target_pct = 10.0
        self.tp_baseline: float | None = None

    @property
    def is_enabled(self) -> bool:
        return self.enabled

    def set_enabled(self, value: bool) -> None:
        self.enabled = bool(value)

    def set_target_pct(self, value: float) -> None:
        self.target_pct = float(value)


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


def test_set_risk_profile() -> None:
    store = MagicMock()
    store.load.return_value = dict(DEFAULTS)
    settings_ns = _settings_namespace()

    with patch("src.gui.models.control_proxy.settings", settings_ns):
        proxy = ControlProxy(config_store=store)
        proxy.set_risk_profile("LIGHT")

    assert settings_ns.risk_profile == "LIGHT"
    store.save.assert_called_once_with(
        {
            "risk_profile": "LIGHT",
            "dry_run": True,
            "martingale_enabled": False,
            "paper_mode": False,
            "martingale_strategy": "CLASSIC",
            "sports_max_horizon_hours": 24,
            "live_orders_refresh_sec": 5,
            "maker_repost_timeout_sec": 60,
            "maker_reprice_ticks": 2,
        }
    )


def test_set_dry_run() -> None:
    store = MagicMock()
    store.load.return_value = dict(DEFAULTS)
    settings_ns = _settings_namespace()

    with patch("src.gui.models.control_proxy.settings", settings_ns):
        proxy = ControlProxy(config_store=store)
        proxy.set_dry_run(False)

    assert settings_ns.dry_run is False
    store.save.assert_called_once_with(
        {
            "risk_profile": "AGGRESSIVE",
            "dry_run": False,
            "martingale_enabled": False,
            "paper_mode": False,
            "martingale_strategy": "CLASSIC",
            "sports_max_horizon_hours": 24,
            "live_orders_refresh_sec": 5,
            "maker_repost_timeout_sec": 60,
            "maker_reprice_ticks": 2,
        }
    )


def test_set_martingale_enabled() -> None:
    store = MagicMock()
    store.load.return_value = dict(DEFAULTS)
    settings_ns = _settings_namespace()

    with patch("src.gui.models.control_proxy.settings", settings_ns):
        proxy = ControlProxy(config_store=store)
        proxy.set_martingale_enabled(True)

    assert settings_ns.martingale_enabled is True
    store.save.assert_called_once_with(
        {
            "risk_profile": "AGGRESSIVE",
            "dry_run": True,
            "martingale_enabled": True,
            "paper_mode": False,
            "martingale_strategy": "CLASSIC",
            "sports_max_horizon_hours": 24,
            "live_orders_refresh_sec": 5,
            "maker_repost_timeout_sec": 60,
            "maker_reprice_ticks": 2,
        }
    )


def test_set_martingale_strategy() -> None:
    store = MagicMock()
    store.load.return_value = dict(DEFAULTS)
    settings_ns = _settings_namespace()

    with patch("src.gui.models.control_proxy.settings", settings_ns):
        proxy = ControlProxy(config_store=store)
        proxy.set_martingale_strategy("FIBONACCI")

    assert settings_ns.martingale_strategy == "FIBONACCI"
    store.save.assert_called_once_with(
        {
            "risk_profile": "AGGRESSIVE",
            "dry_run": True,
            "martingale_enabled": False,
            "paper_mode": False,
            "martingale_strategy": "FIBONACCI",
            "sports_max_horizon_hours": 24,
            "live_orders_refresh_sec": 5,
            "maker_repost_timeout_sec": 60,
            "maker_reprice_ticks": 2,
        }
    )


def test_set_paper_mode() -> None:
    store = MagicMock()
    store.load.return_value = dict(DEFAULTS)
    settings_ns = _settings_namespace()

    with patch("src.gui.models.control_proxy.settings", settings_ns):
        proxy = ControlProxy(config_store=store)
        proxy.set_paper_mode(True)

    assert settings_ns.paper_mode is True
    store.save.assert_called_once_with(
        {
            "risk_profile": "AGGRESSIVE",
            "dry_run": True,
            "martingale_enabled": False,
            "paper_mode": True,
            "martingale_strategy": "CLASSIC",
            "sports_max_horizon_hours": 24,
            "live_orders_refresh_sec": 5,
            "maker_repost_timeout_sec": 60,
            "maker_reprice_ticks": 2,
        }
    )


def test_set_sports_max_horizon_hours() -> None:
    store = MagicMock()
    store.load.return_value = dict(DEFAULTS)
    settings_ns = _settings_namespace()

    with patch("src.gui.models.control_proxy.settings", settings_ns):
        proxy = ControlProxy(config_store=store)
        proxy.set_sports_max_horizon_hours(48)

    assert settings_ns.sports_max_horizon_hours == 48
    store.save.assert_called_once_with(
        {
            "risk_profile": "AGGRESSIVE",
            "dry_run": True,
            "martingale_enabled": False,
            "paper_mode": False,
            "martingale_strategy": "CLASSIC",
            "sports_max_horizon_hours": 48,
            "live_orders_refresh_sec": 5,
            "maker_repost_timeout_sec": 60,
            "maker_reprice_ticks": 2,
        }
    )


def test_set_live_orders_refresh_sec_clamps_to_minimum() -> None:
    store = MagicMock()
    store.load.return_value = dict(DEFAULTS)
    settings_ns = _settings_namespace()

    with patch("src.gui.models.control_proxy.settings", settings_ns):
        proxy = ControlProxy(config_store=store)
        proxy.set_live_orders_refresh_sec(0)

    assert settings_ns.live_orders_refresh_sec == 1
    store.save.assert_called_once_with(
        {
            "risk_profile": "AGGRESSIVE",
            "dry_run": True,
            "martingale_enabled": False,
            "paper_mode": False,
            "martingale_strategy": "CLASSIC",
            "sports_max_horizon_hours": 24,
            "live_orders_refresh_sec": 1,
            "maker_repost_timeout_sec": 60,
            "maker_reprice_ticks": 2,
        }
    )


def test_set_maker_repost_timeout_sec() -> None:
    store = MagicMock()
    store.load.return_value = dict(DEFAULTS)
    settings_ns = _settings_namespace()

    with patch("src.gui.models.control_proxy.settings", settings_ns):
        proxy = ControlProxy(config_store=store)
        proxy.set_maker_repost_timeout_sec(120)

    assert settings_ns.maker_repost_timeout_sec == 120
    store.save.assert_called_once_with(
        {
            "risk_profile": "AGGRESSIVE",
            "dry_run": True,
            "martingale_enabled": False,
            "paper_mode": False,
            "martingale_strategy": "CLASSIC",
            "sports_max_horizon_hours": 24,
            "live_orders_refresh_sec": 5,
            "maker_repost_timeout_sec": 120,
            "maker_reprice_ticks": 2,
        }
    )


def test_set_maker_reprice_ticks() -> None:
    store = MagicMock()
    store.load.return_value = dict(DEFAULTS)
    settings_ns = _settings_namespace()

    with patch("src.gui.models.control_proxy.settings", settings_ns):
        proxy = ControlProxy(config_store=store)
        proxy.set_maker_reprice_ticks(4)

    assert settings_ns.maker_reprice_ticks == 4
    store.save.assert_called_once_with(
        {
            "risk_profile": "AGGRESSIVE",
            "dry_run": True,
            "martingale_enabled": False,
            "paper_mode": False,
            "martingale_strategy": "CLASSIC",
            "sports_max_horizon_hours": 24,
            "live_orders_refresh_sec": 5,
            "maker_repost_timeout_sec": 60,
            "maker_reprice_ticks": 4,
        }
    )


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


def test_take_profit_methods_forward_to_monitor_and_remain_in_memory() -> None:
    store = MagicMock()
    store.load.return_value = dict(DEFAULTS)
    settings_ns = _settings_namespace()
    tp_monitor = _DummyTakeProfitMonitor()

    with patch("src.gui.models.control_proxy.settings", settings_ns):
        proxy = ControlProxy(config_store=store, take_profit_monitor=tp_monitor)
        store.save.reset_mock()
        proxy.set_take_profit_enabled(True)
        proxy.set_take_profit_pct(12.5)

    assert tp_monitor.is_enabled is True
    assert tp_monitor.target_pct == 12.5
    store.save.assert_not_called()


def test_get_take_profit_state_defaults_without_monitor() -> None:
    store = MagicMock()
    store.load.return_value = dict(DEFAULTS)
    settings_ns = _settings_namespace()

    with patch("src.gui.models.control_proxy.settings", settings_ns):
        proxy = ControlProxy(config_store=store)
        state = proxy.get_take_profit_state()

    assert state == {"enabled": False, "target_pct": 10.0, "baseline": None}


def test_get_take_profit_state_reads_monitor_values() -> None:
    store = MagicMock()
    store.load.return_value = dict(DEFAULTS)
    settings_ns = _settings_namespace()
    tp_monitor = _DummyTakeProfitMonitor()
    tp_monitor.enabled = True
    tp_monitor.target_pct = 7.5
    tp_monitor.tp_baseline = 1234.56

    with patch("src.gui.models.control_proxy.settings", settings_ns):
        proxy = ControlProxy(config_store=store, take_profit_monitor=tp_monitor)
        state = proxy.get_take_profit_state()

    assert state == {"enabled": True, "target_pct": 7.5, "baseline": 1234.56}
