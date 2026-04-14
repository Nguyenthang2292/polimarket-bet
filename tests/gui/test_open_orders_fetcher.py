from __future__ import annotations

from types import SimpleNamespace

from src.gui.models.open_orders_fetcher import OpenOrdersFetcher


class _DummyResponse:
    def __init__(self, *, status_code: int, payload=None, text: str = "") -> None:
        self.status_code = status_code
        self._payload = payload
        self.text = text

    def json(self):
        if isinstance(self._payload, Exception):
            raise self._payload
        return self._payload


def test_fetch_open_orders_maps_market_question(monkeypatch) -> None:
    fetcher = OpenOrdersFetcher(
        host="https://clob.polymarket.com",
        api_key="key",
        api_secret="secret",
        api_passphrase="pass",
        maker_address="0xmaker",
        funder_address="0xfunder",
    )

    calls: list[tuple[str, dict | None]] = []

    def _fake_get(url: str, **kwargs):
        calls.append((url, kwargs.get("params")))
        if url.endswith("/data/orders"):
            return _DummyResponse(
                status_code=200,
                payload=[
                    {
                        "id": "ord-1",
                        "asset_id": "asset-1",
                        "price": "0.12",
                        "original_size": "5.0",
                        "size_matched": "0.0",
                        "created_at": "2026-04-01T08:23:05Z",
                        "outcome": "Yes",
                    }
                ],
            )
        return _DummyResponse(status_code=200, payload=[{"question": "Will Team A win?"}])

    monkeypatch.setattr("src.gui.models.open_orders_fetcher.httpx.get", _fake_get)

    orders = fetcher.fetch_open_orders()
    assert len(orders) == 1
    assert orders[0]["id"] == "ord-1"
    assert orders[0]["question"] == "Will Team A win?"
    assert calls[0][0].endswith("/data/orders")
    assert calls[0][1] == {"status": "LIVE"}


def test_fetch_open_order_count_does_not_call_gamma(monkeypatch) -> None:
    fetcher = OpenOrdersFetcher(
        host="https://clob.polymarket.com",
        api_key="key",
        api_secret="secret",
        api_passphrase="pass",
        maker_address="0xmaker",
        funder_address="0xfunder",
    )

    calls: list[str] = []

    def _fake_get(url: str, **kwargs):
        calls.append(url)
        if url.endswith("/data/orders"):
            return _DummyResponse(
                status_code=200,
                payload=[
                    {"id": "ord-1", "asset_id": "asset-1"},
                    {"id": "ord-2", "asset_id": "asset-2"},
                ],
            )
        raise AssertionError("unexpected gamma lookup during count")

    monkeypatch.setattr("src.gui.models.open_orders_fetcher.httpx.get", _fake_get)

    assert fetcher.fetch_open_order_count() == 2
    assert calls == ["https://clob.polymarket.com/data/orders"]


def test_cancel_order_success_and_error(monkeypatch) -> None:
    fetcher = OpenOrdersFetcher(
        host="https://clob.polymarket.com",
        api_key="key",
        api_secret="secret",
        api_passphrase="pass",
        maker_address="0xmaker",
        funder_address="0xfunder",
    )

    captured: dict[str, object] = {}

    def _fake_delete(method: str, url: str, **kwargs):
        captured["method"] = method
        captured["url"] = url
        captured["body"] = kwargs.get("content")
        captured["headers"] = kwargs.get("headers")
        return _DummyResponse(status_code=200)

    monkeypatch.setattr(
        "src.gui.models.open_orders_fetcher.httpx.request",
        _fake_delete,
    )
    assert fetcher.cancel_order("ord-1") is True
    assert captured["method"] == "DELETE"
    assert captured["url"] == "https://clob.polymarket.com/order"
    assert captured["body"] == '{"orderID":"ord-1"}'

    monkeypatch.setattr(
        "src.gui.models.open_orders_fetcher.httpx.request",
        lambda *args, **kwargs: _DummyResponse(status_code=500, text="internal error"),
    )
    assert fetcher.cancel_order("ord-1") is False


def test_from_runtime_settings_builds_fetcher(monkeypatch) -> None:
    runtime_settings = SimpleNamespace(
        polymarket_host="https://clob.polymarket.com",
        polymarket_api_key="key",
        polymarket_api_secret="secret",
        polymarket_api_passphrase="pass",
        polymarket_funder_address="0xmaker",
        polymarket_private_key="0x59c6995e998f97a5a0044966f0945382db6d7f8f4abf0a0f6a1c9f5a04b9b9f2",
    )

    fetcher = OpenOrdersFetcher.from_runtime_settings(runtime_settings)
    assert fetcher is not None
    assert fetcher.is_configured() is True

    runtime_settings.polymarket_api_key = ""
    assert OpenOrdersFetcher.from_runtime_settings(runtime_settings) is None


def test_cancel_order_poly_address_uses_funder_signer(monkeypatch) -> None:
    fetcher = OpenOrdersFetcher(
        host="https://clob.polymarket.com",
        api_key="key",
        api_secret="secret",
        api_passphrase="pass",
        maker_address="0xMakerProxy",
        funder_address="0xEoaSigner",  # signer/funder address used for L2 headers
    )

    captured: dict[str, object] = {}

    def _fake_delete(method: str, url: str, **kwargs):
        captured["headers"] = kwargs.get("headers", {})
        return _DummyResponse(status_code=200)

    monkeypatch.setattr("src.gui.models.open_orders_fetcher.httpx.request", _fake_delete)
    fetcher.cancel_order("ord-1")
    headers = captured.get("headers")
    assert isinstance(headers, dict)
    assert headers.get("POLY_ADDRESS") == "0xEoaSigner"


def test_cancel_order_stores_last_cancel_error_on_http_failure(monkeypatch) -> None:
    fetcher = OpenOrdersFetcher(
        host="https://clob.polymarket.com",
        api_key="key",
        api_secret="secret",
        api_passphrase="pass",
        maker_address="0xmaker",
        funder_address="0xfunder",
    )

    monkeypatch.setattr(
        "src.gui.models.open_orders_fetcher.httpx.request",
        lambda *args, **kwargs: _DummyResponse(status_code=403, text="forbidden"),
    )
    assert fetcher.cancel_order("ord-1") is False
    assert fetcher.last_cancel_error is not None
    assert "403" in fetcher.last_cancel_error


def test_cancel_order_stores_last_cancel_error_on_exception(monkeypatch) -> None:
    fetcher = OpenOrdersFetcher(
        host="https://clob.polymarket.com",
        api_key="key",
        api_secret="secret",
        api_passphrase="pass",
        maker_address="0xmaker",
        funder_address="0xfunder",
    )

    def _raise(*args, **kwargs):
        raise ConnectionError("connection reset")

    monkeypatch.setattr("src.gui.models.open_orders_fetcher.httpx.request", _raise)
    assert fetcher.cancel_order("ord-1") is False
    assert fetcher.last_cancel_error == "connection reset"


def test_cancel_order_clears_error_on_success(monkeypatch) -> None:
    fetcher = OpenOrdersFetcher(
        host="https://clob.polymarket.com",
        api_key="key",
        api_secret="secret",
        api_passphrase="pass",
        maker_address="0xmaker",
        funder_address="0xfunder",
    )
    fetcher._last_cancel_error = "stale previous error"

    monkeypatch.setattr(
        "src.gui.models.open_orders_fetcher.httpx.request",
        lambda *args, **kwargs: _DummyResponse(status_code=200),
    )
    assert fetcher.cancel_order("ord-1") is True
    assert fetcher.last_cancel_error is None


def test_is_order_live_returns_expected_values(monkeypatch) -> None:
    fetcher = OpenOrdersFetcher(
        host="https://clob.polymarket.com",
        api_key="key",
        api_secret="secret",
        api_passphrase="pass",
        maker_address="0xmaker",
        funder_address="0xfunder",
    )

    monkeypatch.setattr(
        "src.gui.models.open_orders_fetcher.httpx.get",
        lambda *args, **kwargs: _DummyResponse(
            status_code=200,
            payload={"data": [{"id": "ord-1"}]},
        ),
    )
    assert fetcher.is_order_live("ord-1") is True
    assert fetcher.is_order_live("ord-2") is False
