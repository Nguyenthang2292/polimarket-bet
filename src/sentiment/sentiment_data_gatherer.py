from __future__ import annotations

import asyncio
import re
from dataclasses import dataclass

import structlog

from src.sentiment.protocols import RSSLike, RedditLike, TwitterLike

logger = structlog.get_logger()


@dataclass(frozen=True)
class SentimentGatheredData:
    raw_texts: list[str]
    source_counts: dict[str, int]
    degraded: bool = False
    fallback_used: bool = False


class SentimentDataGatherer:
    def __init__(
        self,
        twitter_client: TwitterLike | None,
        reddit_client: RedditLike,
        rss_client: RSSLike,
        max_texts_total: int = 40,
    ) -> None:
        self.twitter_client = twitter_client
        self.reddit_client = reddit_client
        self.rss_client = rss_client
        self.max_texts_total = max(int(max_texts_total), 1)

    async def astart(self) -> None:
        clients = [self.twitter_client, self.reddit_client, self.rss_client]
        for client in clients:
            if client is None:
                continue
            astart = getattr(client, "astart", None)
            if callable(astart):
                await astart()

    async def aclose(self) -> None:
        clients = [self.twitter_client, self.reddit_client, self.rss_client]
        for client in clients:
            if client is None:
                continue
            aclose = getattr(client, "aclose", None)
            if callable(aclose):
                await aclose()

    async def gather(self, market_question: str, search_keywords: list[str]) -> SentimentGatheredData:
        query = self._build_query(market_question, search_keywords)
        tasks: list[tuple[str, asyncio.Task[list[str]]]] = []
        if self.twitter_client is not None:
            tasks.append(("twitter", asyncio.create_task(self.twitter_client.search_tweets(query, max_results=20))))
        tasks.append(("reddit", asyncio.create_task(self.reddit_client.search_posts(query, max_results=20))))
        tasks.append(("rss", asyncio.create_task(self.rss_client.search_items(query, max_results=15))))

        raw_texts: list[str] = []
        source_counts: dict[str, int] = {}
        for source, task in tasks:
            try:
                texts = await task
            except Exception as exc:
                logger.warning("sentiment.source_failed", source=source, error=str(exc))
                texts = []
            cleaned = self._dedupe_and_truncate(texts)
            source_counts[source] = len(cleaned)
            raw_texts.extend(cleaned)

        merged = self._dedupe_and_truncate(raw_texts)
        degraded = len(merged) == 0 or source_counts.get("twitter", 0) == 0
        fallback_used = source_counts.get("twitter", 0) == 0 and (source_counts.get("reddit", 0) > 0 or source_counts.get("rss", 0) > 0)
        return SentimentGatheredData(
            raw_texts=merged,
            source_counts=source_counts,
            degraded=degraded,
            fallback_used=fallback_used,
        )

    @staticmethod
    def _build_query(market_question: str, search_keywords: list[str]) -> str:
        keywords = [keyword.strip() for keyword in search_keywords if keyword and keyword.strip()]
        if keywords:
            return " ".join(dict.fromkeys(keywords))

        question = str(market_question or "").strip()
        if not question:
            return "sports"

        phrases = re.findall(r"(?:[A-Z][\w.&'-]*(?:\s+[A-Z][\w.&'-]*)+)", question)
        if phrases:
            return " ".join(dict.fromkeys(phrases))

        tokens = [token for token in re.findall(r"[A-Za-z0-9][A-Za-z0-9'&.-]+", question) if len(token) >= 3]
        return " ".join(dict.fromkeys(tokens[:6])) if tokens else question

    def _dedupe_and_truncate(self, texts: list[str]) -> list[str]:
        unique: list[str] = []
        seen: set[str] = set()
        for text in texts:
            cleaned = str(text or "").strip()
            normalized = re.sub(r"\s+", " ", cleaned).lower()
            if not cleaned or normalized in seen:
                continue
            seen.add(normalized)
            unique.append(cleaned)
            if len(unique) >= self.max_texts_total:
                break
        return unique