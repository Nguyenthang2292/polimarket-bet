from __future__ import annotations

from types import SimpleNamespace

from src.pytrends import (
    ResponseError,
    TooManyRequestsError,
    TrendReq,
    __all__,
    get_daily_data,
)


def test_public_exports_are_available() -> None:
    assert TrendReq is not None
    assert callable(get_daily_data)
    assert "TrendReq" in __all__
    assert "get_daily_data" in __all__
    assert "ResponseError" in __all__
    assert "TooManyRequestsError" in __all__


def test_response_error_from_response_preserves_status_and_response() -> None:
    response = SimpleNamespace(status_code=503)
    err = ResponseError.from_response(response)

    assert isinstance(err, ResponseError)
    assert "503" in str(err)
    assert err.response is response


def test_too_many_requests_error_is_response_error() -> None:
    response = SimpleNamespace(status_code=429)
    err = TooManyRequestsError.from_response(response)

    assert isinstance(err, TooManyRequestsError)
    assert isinstance(err, ResponseError)
    assert err.response is response
