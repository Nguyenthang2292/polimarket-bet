from __future__ import annotations

from datetime import date
import importlib
from typing import Any
from unittest.mock import MagicMock

import pytest

import src.pytrends.dailydata as dailydata
from src.pytrends.exceptions import ResponseError

pd = importlib.import_module("pandas")


def test_get_last_date_of_month_handles_leap_year() -> None:
    assert dailydata.get_last_date_of_month(2024, 2) == date(2024, 2, 29)
    assert dailydata.get_last_date_of_month(2025, 2) == date(2025, 2, 28)


def test_convert_dates_to_timeframe() -> None:
    start = date(2024, 1, 1)
    stop = date(2024, 1, 31)
    assert dailydata.convert_dates_to_timeframe(start, stop) == "2024-01-01 2024-01-31"


def test_fetch_data_success_path() -> None:
    expected = pd.DataFrame({"bitcoin": [1, 2, 3]})
    pytrends = MagicMock()
    pytrends.interest_over_time.return_value = expected
    build_payload = MagicMock()

    actual = dailydata._fetch_data(pytrends, build_payload, "2024-01-01 2024-01-31")

    build_payload.assert_called_once_with(timeframe="2024-01-01 2024-01-31")
    assert actual.equals(expected)


def test_fetch_data_retries_on_response_error(monkeypatch: pytest.MonkeyPatch) -> None:
    pytrends = MagicMock()
    pytrends.interest_over_time.return_value = pd.DataFrame({"bitcoin": [10]})

    sleep_calls: list[int] = []
    monkeypatch.setattr(dailydata, "sleep", lambda seconds: sleep_calls.append(seconds))

    response = MagicMock(status_code=429)

    def always_fail(*, timeframe: str) -> None:
        raise ResponseError("rate limited", response)

    actual = dailydata._fetch_data(pytrends, always_fail, "2024-01-01 2024-01-31")

    assert sleep_calls == [60, 65, 70, 75]
    assert actual.equals(pd.DataFrame({"bitcoin": [10]}))


def test_get_daily_data_builds_scaled_output(monkeypatch: pytest.MonkeyPatch) -> None:
    monthly = pd.DataFrame(
        {"bitcoin": [100, 50]},
        index=pd.to_datetime(["2024-01-01", "2024-02-01"]),
    )
    daily_jan = pd.DataFrame(
        {"bitcoin": [20, 40], "isPartial": [False, False]},
        index=pd.to_datetime(["2024-01-01", "2024-01-02"]),
    )
    daily_feb = pd.DataFrame(
        {"bitcoin": [10, 30], "isPartial": [False, False]},
        index=pd.to_datetime(["2024-02-01", "2024-02-02"]),
    )

    class FakeTrendReq:
        def __init__(self, hl: str, tz: int) -> None:
            self.hl = hl
            self.tz = tz
            self.build_payload = MagicMock()

    fake_instance = FakeTrendReq("en-US", 360)

    monkeypatch.setattr(dailydata, "TrendReq", lambda hl, tz: fake_instance)

    timeframes: list[str] = []
    returns = iter([monthly, daily_jan, daily_feb])

    def fake_fetch(pytrends, build_payload, timeframe: str) -> Any:
        timeframes.append(timeframe)
        build_payload(timeframe=timeframe)
        return next(returns)

    sleep_calls: list[float] = []
    monkeypatch.setattr(dailydata, "_fetch_data", fake_fetch)
    monkeypatch.setattr(dailydata, "sleep", lambda seconds: sleep_calls.append(seconds))

    result = dailydata.get_daily_data(
        "bitcoin",
        start_year=2024,
        start_mon=1,
        stop_year=2024,
        stop_mon=2,
        geo="US",
        verbose=False,
        wait_time=0.25,
    )

    assert timeframes == [
        "2024-01-01 2024-02-29",
        "2024-01-01 2024-01-31",
        "2024-02-01 2024-02-29",
    ]
    assert sleep_calls == [0.25, 0.25]
    assert result["bitcoin_unscaled"].tolist() == [20, 40, 10, 30]
    assert result["bitcoin_monthly"].tolist() == [100, 100, 50, 50]
    assert result["scale"].tolist() == [1.0, 1.0, 0.5, 0.5]
    assert result["bitcoin"].tolist() == [20.0, 40.0, 5.0, 15.0]
