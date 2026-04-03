from __future__ import annotations

import asyncio
from dataclasses import dataclass
from typing import Any

import structlog

logger = structlog.get_logger()


@dataclass(frozen=True)
class TrendContext:
    keywords: list[str]
    summary: str
    is_empty: bool


class PyTrendsAdapter:
    def __init__(self, mode: str = "auto", alpha_api_key: str = "", alpha_bearer_token: str = ""):
        self.mode = mode
        self.alpha_api_key = alpha_api_key
        self.alpha_bearer_token = alpha_bearer_token

    async def get_trend_context(self, keywords: list[str], timeframe: str = "today 3-m") -> TrendContext:
        normalized_keywords = [kw.strip() for kw in keywords if kw and kw.strip()]
        if not normalized_keywords:
            return TrendContext(
                keywords=[],
                summary="No trend data available.",
                is_empty=True,
            )

        try:
            dataframe = await asyncio.to_thread(
                self._fetch_interest_over_time,
                normalized_keywords,
                timeframe,
            )
            return self._build_context(normalized_keywords, dataframe, timeframe)
        except Exception as exc:
            logger.warning("enrichment.pytrends_failed", error=str(exc), keywords=normalized_keywords)
            return TrendContext(
                keywords=normalized_keywords,
                summary="No trend data available.",
                is_empty=True,
            )

    def _fetch_interest_over_time(self, keywords: list[str], timeframe: str) -> Any:
        from src.pytrends.request import TrendReq

        trend_req = TrendReq(
            mode=self.mode,
            alpha_api_key=self.alpha_api_key or None,
            alpha_bearer_token=self.alpha_bearer_token or None,
        )
        trend_req.build_payload(kw_list=keywords, timeframe=timeframe)
        return trend_req.interest_over_time()

    def _build_context(self, keywords: list[str], dataframe: Any, timeframe: str) -> TrendContext:
        if dataframe is None or getattr(dataframe, "empty", True):
            return TrendContext(
                keywords=keywords,
                summary="No trend data available.",
                is_empty=True,
            )

        entries: list[str] = []
        for keyword in keywords:
            if keyword not in getattr(dataframe, "columns", []):
                continue

            keyword_series = dataframe[keyword]
            if getattr(keyword_series, "empty", True):
                continue

            max_value = int(keyword_series.max())
            peak_index = keyword_series.idxmax()
            last_value = int(keyword_series.iloc[-1])
            peak_date = self._format_index_date(peak_index)
            entries.append(
                f"{keyword} - peak {max_value} at {peak_date}, current {last_value}",
            )

        if not entries:
            return TrendContext(
                keywords=keywords,
                summary="No trend data available.",
                is_empty=True,
            )

        readable_timeframe = self._humanize_timeframe(timeframe)
        summary = f"Google Trends ({readable_timeframe}): " + "; ".join(entries)
        return TrendContext(
            keywords=keywords,
            summary=summary,
            is_empty=False,
        )

    @staticmethod
    def _format_index_date(index_value: Any) -> str:
        if hasattr(index_value, "strftime"):
            return str(index_value.strftime("%Y-%m-%d"))
        return str(index_value)

    @staticmethod
    def _humanize_timeframe(timeframe: str) -> str:
        normalized = timeframe.strip().lower()
        mapping = {
            "today 3-m": "last 3 months",
            "today 12-m": "last 12 months",
            "today 1-m": "last 1 month",
        }
        return mapping.get(normalized, timeframe)
