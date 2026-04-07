from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import httpx

from src.enrichment.exceptions import SerpAPIAuthError, SerpAPIError, SerpAPIQuotaError


@dataclass(frozen=True)
class SerpResult:
    title: str
    snippet: str
    source: str
    link: str
    published_date: str | None


class SerpApiClient:
    BASE_URL = "https://serpapi.com/search"

    def __init__(self, api_key: str, max_results: int = 10, timeout: float = 10.0):
        self.api_key = api_key.strip()
        self.max_results = int(max_results)
        self.timeout = float(timeout)

    async def search_news(self, query: str, timeout: float | None = None) -> list[SerpResult]:
        params: dict[str, str | int] = {
            "q": query,
            "tbm": "nws",
            "api_key": self.api_key,
            "num": self.max_results,
        }

        effective_timeout = timeout if timeout is not None else self.timeout
        try:
            async with httpx.AsyncClient(timeout=effective_timeout) as client:
                response = await client.get(self.BASE_URL, params=params)
        except httpx.TimeoutException as exc:
            raise SerpAPIError("SerpAPI request timed out") from exc
        except httpx.HTTPError as exc:
            raise SerpAPIError(f"SerpAPI request failed: {exc}") from exc

        payload = self._safe_json(response)
        body_text = response.text or ""
        if self._is_quota_error(response.status_code, payload, body_text):
            raise SerpAPIQuotaError("SerpAPI quota exhausted or rate limited")
        if response.status_code in (401, 403):
            raise SerpAPIAuthError(f"SerpAPI auth failed ({response.status_code})")
        if response.status_code >= 400:
            raise SerpAPIError(f"SerpAPI error {response.status_code}: {body_text[:300]}")

        if isinstance(payload, dict):
            error_text = str(payload.get("error", ""))
            if self._is_quota_error(response.status_code, payload, error_text):
                raise SerpAPIQuotaError("SerpAPI quota exhausted or rate limited")
            if response.status_code == 200 and self._is_auth_error(error_text):
                raise SerpAPIAuthError("SerpAPI auth failed")

        return self._parse_results(payload)

    @staticmethod
    def _safe_json(response: httpx.Response) -> dict[str, Any]:
        try:
            payload = response.json()
        except ValueError:
            return {}
        if isinstance(payload, dict):
            return payload
        return {}

    @staticmethod
    def _is_auth_error(text: str) -> bool:
        normalized = text.lower()
        return "unauthorized" in normalized or "invalid api key" in normalized or "forbidden" in normalized

    @classmethod
    def _is_quota_error(cls, status_code: int, payload: dict[str, Any], raw_text: str) -> bool:
        if status_code == 429:
            return True
        error_blob = f"{payload.get('error', '')} {raw_text}".lower()
        quota_markers = (
            "your account has run out",
            "quota",
            "rate limit",
            "too many requests",
            "exceeded your searches",
        )
        return any(marker in error_blob for marker in quota_markers)

    def _parse_results(self, payload: dict[str, Any]) -> list[SerpResult]:
        news_results = payload.get("news_results")
        organic_results = payload.get("organic_results")

        items: list[dict[str, Any]] = []
        if isinstance(news_results, list) and news_results:
            items = [item for item in news_results if isinstance(item, dict)]
        elif isinstance(organic_results, list):
            items = [item for item in organic_results if isinstance(item, dict)]

        parsed: list[SerpResult] = []
        for item in items:
            source_value = item.get("source")
            source = source_value if isinstance(source_value, str) else ""
            if isinstance(source_value, dict):
                source = str(source_value.get("name", "") or "")

            published_date = item.get("date")
            if published_date is not None:
                published_date = str(published_date)

            parsed.append(
                SerpResult(
                    title=str(item.get("title", "") or ""),
                    snippet=str(item.get("snippet", "") or ""),
                    source=source,
                    link=str(item.get("link", "") or ""),
                    published_date=published_date,
                ),
            )

        return parsed
