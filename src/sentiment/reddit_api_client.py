from __future__ import annotations

from urllib.parse import quote_plus

import httpx
import structlog

from src.enrichment.provider_circuit import ProviderCircuitBreaker, classify_provider_operator_reason

logger = structlog.get_logger()


class RedditAPIClient:
    BASE_URL = "https://www.reddit.com"
    SUBREDDITS = ["PredictIt", "Sportsbook", "sportsball", "sports"]

    def __init__(
        self,
        timeout: float = 10.0,
        max_posts: int = 20,
        user_agent: str = "polymarket-sentiment-bot/1.0",
        provider_circuit: ProviderCircuitBreaker | None = None,
    ) -> None:
        self.timeout = max(float(timeout), 1.0)
        self.max_posts = max(int(max_posts), 1)
        self.user_agent = user_agent
        self.provider_circuit = provider_circuit
        self._client = httpx.AsyncClient(timeout=self.timeout, headers={"User-Agent": self.user_agent})

    async def astart(self) -> None:
        return None

    async def aclose(self) -> None:
        await self._client.aclose()

    async def search_posts(self, query: str, max_results: int = 20) -> list[str]:
        if self.provider_circuit is not None and self.provider_circuit.get("reddit") is not None:
            logger.info("sentiment.reddit_circuit_open", provider="reddit")
            return []

        query_text = str(query or "").strip()
        if not query_text:
            return []

        limit = max(int(max_results), 1)
        candidates: list[str] = []
        endpoints = [
            f"{self.BASE_URL}/search.json?q={quote_plus(query_text)}&sort=new&limit=25&type=link",
        ]
        endpoints.extend(
            f"{self.BASE_URL}/r/{quote_plus(subreddit)}/search.json?q={quote_plus(query_text)}&sort=new&limit=25&restrict_sr=1&type=link"
            for subreddit in self.SUBREDDITS[:3]
        )

        try:
            for url in endpoints:
                response = await self._client.get(url)
                if response.status_code == 429:
                    raise httpx.HTTPStatusError("reddit rate limit", request=response.request, response=response)
                response.raise_for_status()
                payload = response.json()
                for child in payload.get("data", {}).get("children", []):
                    data = child.get("data") or {}
                    title = str(data.get("title") or "").strip()
                    body = str(data.get("selftext") or "").strip()
                    text = " \n".join(part for part in (title, body) if part).strip()
                    if text:
                        candidates.append(text)
                    if len(candidates) >= limit:
                        return candidates[:limit]
        except httpx.HTTPStatusError as exc:
            reason = classify_provider_operator_reason(exc)
            logger.warning("sentiment.reddit_request_failed", error=str(exc), reason=reason)
            if self.provider_circuit is not None and reason in {"api_rate_limit", "quota", "operator_error"}:
                self.provider_circuit.open("reddit", kind="transient", reason=reason, detail=str(exc))
            return []
        except Exception as exc:
            logger.warning("sentiment.reddit_request_failed", error=str(exc))
            return []

        return candidates[:limit]