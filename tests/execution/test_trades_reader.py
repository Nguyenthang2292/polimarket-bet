from __future__ import annotations

from src.execution.trades_reader import TradesReader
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


def test_fetch_trades_returns_rows_on_200(monkeypatch) -> None:
    reader = TradesReader(
        host="https://clob.polymarket.com",
        api_key="key",
        api_secret="secret",
        api_passphrase="pass",
        maker_address="0xmaker",
        funder_address="0xfunder",
    )

    def _fake_get(url: str, **kwargs):
        assert url == "https://clob.polymarket.com/data/trades"
        assert kwargs.get("timeout") == 8.0
        return _DummyResponse(
            status_code=200,
            payload={
                "data": [
                    {
                        "order_id": "ord-1",
                        "price": "0.52",
                        "size": "10",
                        "side": "BUY",
                    }
                ]
            },
        )

    monkeypatch.setattr("src.execution.trades_reader.httpx.get", _fake_get)

    rows = reader.fetch_trades()
    assert rows == [{"order_id": "ord-1", "price": "0.52", "size": "10", "side": "BUY"}]
    assert reader.last_fetch_failed is False


def test_fetch_trades_returns_empty_on_http_error(monkeypatch) -> None:
    reader = TradesReader(
        host="https://clob.polymarket.com",
        api_key="key",
        api_secret="secret",
        api_passphrase="pass",
        maker_address="0xmaker",
        funder_address="0xfunder",
    )

    monkeypatch.setattr(
        "src.execution.trades_reader.httpx.get",
        lambda *args, **kwargs: _DummyResponse(status_code=401, text="unauthorized"),
    )
    assert reader.fetch_trades() == []
    assert reader.last_fetch_failed is True

    monkeypatch.setattr(
        "src.execution.trades_reader.httpx.get",
        lambda *args, **kwargs: _DummyResponse(status_code=500, text="internal error"),
    )
    assert reader.fetch_trades() == []
    assert reader.last_fetch_failed is True


def test_fetch_trades_for_order_filters_rows(monkeypatch) -> None:
    reader = TradesReader(
        host="https://clob.polymarket.com",
        api_key="key",
        api_secret="secret",
        api_passphrase="pass",
        maker_address="0xmaker",
        funder_address="0xfunder",
    )

    monkeypatch.setattr(
        "src.execution.trades_reader.httpx.get",
        lambda *args, **kwargs: _DummyResponse(
            status_code=200,
            payload={
                "trades": [
                    {"order_id": "ord-1", "price": "0.60", "size": "5", "side": "BUY"},
                    {"order_id": "ord-2", "price": "0.65", "size": "3", "side": "SELL"},
                    {"order_id": "ord-1", "price": "0.70", "size": "2", "side": "SELL"},
                ]
            },
        ),
    )

    rows = reader.fetch_trades_for_order("ord-1")
    assert len(rows) == 2
    assert all(row["order_id"] == "ord-1" for row in rows)


def test_from_open_orders_fetcher_copies_credentials() -> None:
    fetcher = OpenOrdersFetcher(
        host="https://clob.polymarket.com",
        api_key="key",
        api_secret="secret",
        api_passphrase="pass",
        maker_address="0xmaker",
        funder_address="0xfunder",
        timeout=3.5,
    )

    reader = TradesReader.from_open_orders_fetcher(fetcher)
    assert reader.is_configured() is True
    assert reader._host == "https://clob.polymarket.com"
    assert reader._maker_address == "0xmaker"
    assert reader._funder_address == "0xfunder"
    assert reader._timeout == 3.5
