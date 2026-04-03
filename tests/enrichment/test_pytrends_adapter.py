from __future__ import annotations

from datetime import datetime, timezone

import pytest

from src.enrichment.pytrends_adapter import PyTrendsAdapter


class _FakeIloc:
    def __init__(self, values: list[int]) -> None:
        self._values = values

    def __getitem__(self, index: int) -> int:
        return self._values[index]


class _FakeSeries:
    def __init__(self, values: list[int], dates: list[datetime]) -> None:
        self._values = values
        self._dates = dates
        self.empty = len(values) == 0
        self.iloc = _FakeIloc(values)

    def max(self) -> int:
        return max(self._values)

    def idxmax(self) -> datetime:
        best_index = self._values.index(max(self._values))
        return self._dates[best_index]


class _FakeDataFrame:
    def __init__(self, mapping: dict[str, _FakeSeries]) -> None:
        self._mapping = mapping
        self.columns = list(mapping.keys())
        self.empty = not mapping

    def __getitem__(self, key: str) -> _FakeSeries:
        return self._mapping[key]


@pytest.mark.asyncio
async def test_get_trend_context_returns_empty_when_pytrends_raises() -> None:
    adapter = PyTrendsAdapter()
    adapter._fetch_interest_over_time = lambda *_args, **_kwargs: (_ for _ in ()).throw(RuntimeError("boom"))  # type: ignore[method-assign]

    context = await adapter.get_trend_context(["soccer"], timeframe="today 3-m")

    assert context.is_empty is True
    assert context.summary == "No trend data available."
    assert context.keywords == ["soccer"]


@pytest.mark.asyncio
async def test_get_trend_context_builds_expected_summary_when_data_available() -> None:
    adapter = PyTrendsAdapter()
    dates = [
        datetime(2026, 3, 10, tzinfo=timezone.utc),
        datetime(2026, 3, 20, tzinfo=timezone.utc),
        datetime(2026, 4, 1, tzinfo=timezone.utc),
    ]
    dataframe = _FakeDataFrame({"soccer": _FakeSeries([22, 91, 63], dates)})
    adapter._fetch_interest_over_time = lambda *_args, **_kwargs: dataframe  # type: ignore[method-assign]

    context = await adapter.get_trend_context(["soccer"], timeframe="today 3-m")

    assert context.is_empty is False
    assert context.summary == (
        "Google Trends (last 3 months): soccer - peak 91 at 2026-03-20, current 63"
    )
