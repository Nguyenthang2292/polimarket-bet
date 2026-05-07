from __future__ import annotations

from datetime import datetime, timezone

import feedparser
import httpx
import structlog

from src.enrichment.provider_circuit import ProviderCircuitBreaker

logger = structlog.get_logger()

SPORTS_RSS_FEEDS = [
    "https://www.espn.com/espn/rss/news",
    "https://feeds.bbci.co.uk/sport/rss.xml",
    "https://www.skysports.com/rss/12040",
    "https://www.thescore.com/rss/news.xml",
]


class RSSFeedClient:
    def __init__(
        self,
        feeds: list[str] | None = None,
        max_items_per_feed: int = 10,
        timeout: float = 5.0,
        max_age_hours: float = 6.0,
        provider_circuit: ProviderCircuitBreaker | None = None,
    ) -> None:
        self.feeds = list(feeds or SPORTS_RSS_FEEDS)
        self.max_items_per_feed = max(int(max_items_per_feed), 1)
        self.timeout = max(float(timeout), 1.0)
        self.max_age_hours = max(float(max_age_hours), 0.0)
        self.provider_circuit = provider_circuit
        self._client = httpx.AsyncClient(
            timeout=self.timeout,
            headers={"User-Agent": "polymarket-sentiment-bot/1.0"},
        )

    async def astart(self) -> None:
        return None

    async def aclose(self) -> None:
        await self._client.aclose()

    async def search_items(self, query: str, max_results: int = 15) -> list[str]:
        query_text = str(query or "").strip().lower()
        if not query_text:
            return []

        limit = max(int(max_results), 1)
        results: list[str] = []
        now = datetime.now(timezone.utc)
        keywords = [token for token in _tokenize_query(query_text) if token]

        for feed_url in self.feeds:
            try:
                response = await self._client.get(feed_url)
                response.raise_for_status()
                # feedparser handles RSS 1/2, Atom, and malformed XML gracefully
                parsed = feedparser.parse(response.text)
            except Exception as exc:
                logger.warning("sentiment.rss_feed_failed", feed=feed_url, error=str(exc))
                continue

            for entry in parsed.entries[: self.max_items_per_feed]:
                title = str(getattr(entry, "title", "") or "").strip()
                summary = str(getattr(entry, "summary", "") or "").strip()
                text = " \n".join(part for part in (title, summary) if part).strip()
                if not text:
                    continue

                # keyword relevance filter
                if keywords and not any(kw in text.lower() for kw in keywords):
                    continue

                # freshness filter using feedparser's parsed_time struct
                if self.max_age_hours > 0:
                    published_parsed = getattr(entry, "published_parsed", None)
                    if published_parsed is not None:
                        try:
                            published = datetime(*published_parsed[:6], tzinfo=timezone.utc)
                            age_hours = (now - published).total_seconds() / 3600.0
                            if age_hours > self.max_age_hours:
                                continue
                        except Exception:
                            pass  # malformed date → include item (safe default)

                results.append(text)
                if len(results) >= limit:
                    return results[:limit]

        return results[:limit]


def _tokenize_query(query: str) -> list[str]:
    tokens = []
    for raw in query.replace("/", " ").replace("-", " ").split():
        clean = "".join(ch for ch in raw if ch.isalnum())
        if len(clean) >= 3:
            tokens.append(clean.lower())
    return tokens
