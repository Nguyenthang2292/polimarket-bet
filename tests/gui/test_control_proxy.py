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
        iching_filter_enabled=False,
    )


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
    }
    settings_ns = _settings_namespace()

    with patch("src.gui.models.control_proxy.settings", settings_ns):
        ControlProxy(config_store=store)

    assert settings_ns.risk_profile == "LIGHT"
    assert settings_ns.dry_run is False
    assert settings_ns.martingale_enabled is True
    assert settings_ns.paper_mode is True
    assert settings_ns.martingale_strategy == "FIBONACCI"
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
