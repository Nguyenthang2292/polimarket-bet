from unittest.mock import MagicMock, patch

from src.control.circuit_breaker import CircuitState
from src.gui.models.control_proxy import ControlProxy


def test_activate_kill_switch() -> None:
    ks = MagicMock()
    proxy = ControlProxy(kill_switch=ks)
    proxy.activate_kill_switch()
    ks.activate.assert_called_once()


def test_kill_switch_status_active() -> None:
    ks = MagicMock()
    ks.is_active.return_value = True
    proxy = ControlProxy(kill_switch=ks)
    assert proxy.kill_switch_active() is True


def test_circuit_breaker_state() -> None:
    cb = MagicMock()
    cb.state = CircuitState.CLOSED
    cb.failure_threshold = 5
    cb._failures = 2
    proxy = ControlProxy(circuit_breaker=cb)
    state = proxy.circuit_breaker_state()
    assert state["state"] == "CLOSED"
    assert state["failures"] == 2
    assert state["threshold"] == 5


def test_reset_circuit_breaker() -> None:
    cb = MagicMock()
    proxy = ControlProxy(circuit_breaker=cb)
    proxy.reset_circuit_breaker()
    cb.record_success.assert_called_once()


def test_set_risk_profile() -> None:
    proxy = ControlProxy()
    with patch("src.gui.models.control_proxy.settings") as mock_settings:
        proxy.set_risk_profile("LIGHT")
        assert mock_settings.risk_profile == "LIGHT"


def test_set_dry_run() -> None:
    proxy = ControlProxy()
    with patch("src.gui.models.control_proxy.settings") as mock_settings:
        proxy.set_dry_run(False)
        assert mock_settings.dry_run is False


def test_set_martingale_enabled() -> None:
    proxy = ControlProxy()
    with patch("src.gui.models.control_proxy.settings") as mock_settings:
        proxy.set_martingale_enabled(True)
        assert mock_settings.martingale_enabled is True


def test_set_martingale_strategy() -> None:
    proxy = ControlProxy()
    with patch("src.gui.models.control_proxy.settings") as mock_settings:
        proxy.set_martingale_strategy("FIBONACCI")
        assert mock_settings.martingale_strategy == "FIBONACCI"


def test_set_paper_mode() -> None:
    proxy = ControlProxy()
    with patch("src.gui.models.control_proxy.settings") as mock_settings:
        proxy.set_paper_mode(True)
        assert mock_settings.paper_mode is True
