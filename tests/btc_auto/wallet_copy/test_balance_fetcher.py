from __future__ import annotations

from typing import Any

import httpx
import pytest

from src.btc_auto.wallet_copy.balance_fetcher import BalanceFetchError, BalanceFetcher


def test_encode_balance_of_builds_expected_data() -> None:
    encoded = BalanceFetcher._encode_balance_of("0x0000000000000000000000000000000000000001")
    assert encoded.startswith("0x70a08231")
    assert len(encoded) == 74
    assert encoded.endswith("0000000000000000000000000000000000000001")


def test_encode_balance_of_normalizes_to_lowercase() -> None:
    encoded = BalanceFetcher._encode_balance_of("0xAbCdEf0000000000000000000000000000000001")
    assert encoded.endswith("abcdef0000000000000000000000000000000001")


def test_encode_balance_of_accepts_without_0x_prefix() -> None:
    with_prefix = BalanceFetcher._encode_balance_of("0x00000000000000000000000000000000000000ab")
    without_prefix = BalanceFetcher._encode_balance_of("00000000000000000000000000000000000000ab")
    assert with_prefix == without_prefix


def test_encode_balance_of_left_pads_short_hex_address() -> None:
    encoded = BalanceFetcher._encode_balance_of("0xABCD")
    assert encoded.endswith("000000000000000000000000000000000000abcd")
    assert len(encoded) == 74


def test_encode_balance_of_rejects_empty_address() -> None:
    with pytest.raises(ValueError):
        BalanceFetcher._encode_balance_of("")


def test_encode_balance_of_rejects_non_hex() -> None:
    with pytest.raises(ValueError):
        BalanceFetcher._encode_balance_of("0xgg")


def test_encode_balance_of_rejects_too_long_hex() -> None:
    with pytest.raises(ValueError):
        BalanceFetcher._encode_balance_of("0x" + ("a" * 41))


def test_decode_uint256_to_usdc_handles_zero() -> None:
    value = BalanceFetcher._decode_uint256_to_usdc("0x0")
    assert value == 0.0


def test_decode_uint256_to_usdc_handles_100_usdc() -> None:
    value = BalanceFetcher._decode_uint256_to_usdc("0x5f5e100")
    assert value == 100.0


def test_decode_uint256_to_usdc_handles_1_usdc() -> None:
    value = BalanceFetcher._decode_uint256_to_usdc("0xf4240")
    assert value == 1.0


def test_decode_uint256_to_usdc_handles_fractional_value() -> None:
    value = BalanceFetcher._decode_uint256_to_usdc("0x1")
    assert value == pytest.approx(0.000001)


def test_decode_uint256_to_usdc_handles_large_value() -> None:
    value = BalanceFetcher._decode_uint256_to_usdc(hex(1_000_000 * (10**6)))
    assert value == pytest.approx(1_000_000.0)


def test_decode_uint256_to_usdc_handles_0x_as_zero() -> None:
    value = BalanceFetcher._decode_uint256_to_usdc("0x")
    assert value == 0.0


def test_decode_uint256_to_usdc_rejects_empty_string() -> None:
    with pytest.raises(ValueError):
        BalanceFetcher._decode_uint256_to_usdc("")


def test_decode_uint256_to_usdc_rejects_non_hex() -> None:
    with pytest.raises(ValueError):
        BalanceFetcher._decode_uint256_to_usdc("foobar")


class _DummyResponse:
    def __init__(self, *, status_code: int = 200, json_data: Any = None, json_error: Exception | None = None) -> None:
        self.status_code = status_code
        self._json_data = json_data
        self._json_error = json_error

    def json(self) -> Any:
        if self._json_error is not None:
            raise self._json_error
        return self._json_data


class _DummyAsyncClient:
    def __init__(self, *, response: _DummyResponse | None = None, post_error: Exception | None = None, **_: Any) -> None:
        self._response = response
        self._post_error = post_error

    async def __aenter__(self) -> _DummyAsyncClient:
        return self

    async def __aexit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        _ = (exc_type, exc, tb)
        return None

    async def post(self, url: str, json: dict[str, Any]) -> _DummyResponse:
        _ = (url, json)
        if self._post_error is not None:
            raise self._post_error
        assert self._response is not None
        return self._response


@pytest.mark.asyncio
async def test_eth_call_success(monkeypatch: pytest.MonkeyPatch) -> None:
    response = _DummyResponse(json_data={"result": "0x1"})

    def _factory(*args: Any, **kwargs: Any) -> _DummyAsyncClient:
        _ = args
        return _DummyAsyncClient(response=response, **kwargs)

    monkeypatch.setattr(httpx, "AsyncClient", _factory)
    fetcher = BalanceFetcher(polygon_rpc_url="https://rpc-1")
    result = await fetcher._eth_call(rpc_url="https://rpc-1", to="0xabc", data="0x01")
    assert result == "0x1"


@pytest.mark.asyncio
async def test_eth_call_http_non_200_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    response = _DummyResponse(status_code=500, json_data={"result": "0x1"})

    def _factory(*args: Any, **kwargs: Any) -> _DummyAsyncClient:
        _ = args
        return _DummyAsyncClient(response=response, **kwargs)

    monkeypatch.setattr(httpx, "AsyncClient", _factory)
    fetcher = BalanceFetcher(polygon_rpc_url="https://rpc-1")
    with pytest.raises(RuntimeError):
        await fetcher._eth_call(rpc_url="https://rpc-1", to="0xabc", data="0x01")


@pytest.mark.asyncio
async def test_eth_call_rpc_error_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    response = _DummyResponse(json_data={"error": {"code": -32000, "message": "execution reverted"}})

    def _factory(*args: Any, **kwargs: Any) -> _DummyAsyncClient:
        _ = args
        return _DummyAsyncClient(response=response, **kwargs)

    monkeypatch.setattr(httpx, "AsyncClient", _factory)
    fetcher = BalanceFetcher(polygon_rpc_url="https://rpc-1")
    with pytest.raises(RuntimeError):
        await fetcher._eth_call(rpc_url="https://rpc-1", to="0xabc", data="0x01")


@pytest.mark.asyncio
async def test_eth_call_missing_result_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    response = _DummyResponse(json_data={"id": 1})

    def _factory(*args: Any, **kwargs: Any) -> _DummyAsyncClient:
        _ = args
        return _DummyAsyncClient(response=response, **kwargs)

    monkeypatch.setattr(httpx, "AsyncClient", _factory)
    fetcher = BalanceFetcher(polygon_rpc_url="https://rpc-1")
    with pytest.raises(RuntimeError):
        await fetcher._eth_call(rpc_url="https://rpc-1", to="0xabc", data="0x01")


@pytest.mark.asyncio
async def test_eth_call_malformed_json_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    response = _DummyResponse(json_error=ValueError("not json"))

    def _factory(*args: Any, **kwargs: Any) -> _DummyAsyncClient:
        _ = args
        return _DummyAsyncClient(response=response, **kwargs)

    monkeypatch.setattr(httpx, "AsyncClient", _factory)
    fetcher = BalanceFetcher(polygon_rpc_url="https://rpc-1")
    with pytest.raises(ValueError):
        await fetcher._eth_call(rpc_url="https://rpc-1", to="0xabc", data="0x01")


@pytest.mark.asyncio
async def test_get_usdc_balance_returns_none_for_invalid_address() -> None:
    fetcher = BalanceFetcher()
    value = await fetcher.get_usdc_balance("not-an-address")
    assert value is None


@pytest.mark.asyncio
async def test_get_usdc_balance_success(monkeypatch: pytest.MonkeyPatch) -> None:
    fetcher = BalanceFetcher(polygon_rpc_url="https://rpc-1")

    async def _fake_eth_call(*, rpc_url: str, to: str, data: str) -> str:
        _ = (rpc_url, to, data)
        return hex(42_000_000)

    monkeypatch.setattr(fetcher, "_eth_call", _fake_eth_call)
    value = await fetcher.get_usdc_balance("0x0000000000000000000000000000000000000001")
    assert value == pytest.approx(42.0)


@pytest.mark.asyncio
async def test_get_usdc_balance_zero_is_float_not_none(monkeypatch: pytest.MonkeyPatch) -> None:
    fetcher = BalanceFetcher(polygon_rpc_url="https://rpc-1")

    async def _fake_eth_call(*, rpc_url: str, to: str, data: str) -> str:
        _ = (rpc_url, to, data)
        return "0x0"

    monkeypatch.setattr(fetcher, "_eth_call", _fake_eth_call)
    value = await fetcher.get_usdc_balance("0x0000000000000000000000000000000000000001")
    assert value == 0.0


@pytest.mark.asyncio
async def test_get_usdc_balance_uses_rpc_failover(monkeypatch: pytest.MonkeyPatch) -> None:
    fetcher = BalanceFetcher(polygon_rpc_url="https://rpc-1,https://rpc-2")
    seen_urls: list[str] = []

    async def _fake_eth_call(*, rpc_url: str, to: str, data: str) -> str:
        _ = (to, data)
        seen_urls.append(rpc_url)
        if rpc_url.endswith("rpc-1"):
            raise RuntimeError("first endpoint down")
        return hex(2_000_000)

    monkeypatch.setattr(fetcher, "_eth_call", _fake_eth_call)
    value = await fetcher.get_usdc_balance("0x0000000000000000000000000000000000000001")
    assert value == pytest.approx(2.0)
    assert seen_urls == ["https://rpc-1", "https://rpc-2"]


@pytest.mark.asyncio
async def test_get_usdc_balance_retries_timeout_before_success(monkeypatch: pytest.MonkeyPatch) -> None:
    fetcher = BalanceFetcher(
        polygon_rpc_url="https://rpc-1",
        max_retries_per_rpc=1,
        retry_backoff_sec=0.0,
    )
    calls = {"count": 0}

    async def _fake_eth_call(*, rpc_url: str, to: str, data: str) -> str:
        _ = (rpc_url, to, data)
        calls["count"] += 1
        if calls["count"] == 1:
            raise httpx.TimeoutException("timeout")
        return hex(3_000_000)

    monkeypatch.setattr(fetcher, "_eth_call", _fake_eth_call)
    value = await fetcher.get_usdc_balance("0x0000000000000000000000000000000000000001")
    assert value == pytest.approx(3.0)
    assert calls["count"] == 2


@pytest.mark.asyncio
async def test_get_usdc_balance_rate_limit_failover_after_retries(monkeypatch: pytest.MonkeyPatch) -> None:
    fetcher = BalanceFetcher(
        polygon_rpc_url="https://rpc-1,https://rpc-2",
        max_retries_per_rpc=1,
        retry_backoff_sec=0.0,
    )
    seen_urls: list[str] = []

    async def _fake_eth_call(*, rpc_url: str, to: str, data: str) -> str:
        _ = (to, data)
        seen_urls.append(rpc_url)
        if rpc_url.endswith("rpc-1"):
            raise BalanceFetchError("too many requests", category="rate_limit", retryable=True)
        return hex(2_000_000)

    monkeypatch.setattr(fetcher, "_eth_call", _fake_eth_call)
    value = await fetcher.get_usdc_balance("0x0000000000000000000000000000000000000001")
    assert value == pytest.approx(2.0)
    assert seen_urls == ["https://rpc-1", "https://rpc-1", "https://rpc-2"]


@pytest.mark.asyncio
async def test_get_usdc_balance_does_not_retry_non_retryable_error(monkeypatch: pytest.MonkeyPatch) -> None:
    fetcher = BalanceFetcher(
        polygon_rpc_url="https://rpc-1",
        max_retries_per_rpc=3,
        retry_backoff_sec=0.0,
    )
    calls = {"count": 0}

    async def _fake_eth_call(*, rpc_url: str, to: str, data: str) -> str:
        _ = (rpc_url, to, data)
        calls["count"] += 1
        raise BalanceFetchError("bad response", category="rpc_malformed_response", retryable=False)

    monkeypatch.setattr(fetcher, "_eth_call", _fake_eth_call)
    value = await fetcher.get_usdc_balance("0x0000000000000000000000000000000000000001")
    assert value is None
    assert calls["count"] == 1


@pytest.mark.asyncio
async def test_get_usdc_balance_returns_none_when_all_rpc_fail(monkeypatch: pytest.MonkeyPatch) -> None:
    fetcher = BalanceFetcher(polygon_rpc_url="https://rpc-1,https://rpc-2")

    async def _fake_eth_call(*, rpc_url: str, to: str, data: str) -> str:
        _ = (rpc_url, to, data)
        raise RuntimeError("all endpoints down")

    monkeypatch.setattr(fetcher, "_eth_call", _fake_eth_call)
    value = await fetcher.get_usdc_balance("0x0000000000000000000000000000000000000001")
    assert value is None


@pytest.mark.asyncio
async def test_get_usdc_balance_returns_none_when_decode_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    fetcher = BalanceFetcher(polygon_rpc_url="https://rpc-1")

    async def _fake_eth_call(*, rpc_url: str, to: str, data: str) -> str:
        _ = (rpc_url, to, data)
        return "0xnothex"

    monkeypatch.setattr(fetcher, "_eth_call", _fake_eth_call)
    value = await fetcher.get_usdc_balance("0x0000000000000000000000000000000000000001")
    assert value is None


@pytest.mark.asyncio
async def test_get_usdc_balance_returns_none_on_timeout(monkeypatch: pytest.MonkeyPatch) -> None:
    fetcher = BalanceFetcher(polygon_rpc_url="https://rpc-1")

    async def _fake_eth_call(*, rpc_url: str, to: str, data: str) -> str:
        _ = (rpc_url, to, data)
        raise httpx.TimeoutException("timeout")

    monkeypatch.setattr(fetcher, "_eth_call", _fake_eth_call)
    value = await fetcher.get_usdc_balance("0x0000000000000000000000000000000000000001")
    assert value is None


@pytest.mark.asyncio
async def test_get_usdc_balance_returns_none_on_connect_error(monkeypatch: pytest.MonkeyPatch) -> None:
    fetcher = BalanceFetcher(polygon_rpc_url="https://rpc-1")

    async def _fake_eth_call(*, rpc_url: str, to: str, data: str) -> str:
        _ = (rpc_url, to, data)
        raise httpx.ConnectError("connect", request=httpx.Request("POST", "https://rpc-1"))

    monkeypatch.setattr(fetcher, "_eth_call", _fake_eth_call)
    value = await fetcher.get_usdc_balance("0x0000000000000000000000000000000000000001")
    assert value is None
