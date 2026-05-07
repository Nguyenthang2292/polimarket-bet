from __future__ import annotations

from urllib.parse import quote_plus

import structlog

from src.enrichment.provider_circuit import ProviderCircuitBreaker
from src.enrichment.web_session_manager import WebSessionManager

logger = structlog.get_logger()


class TwitterWebClient:
    def __init__(
        self,
        session_manager: WebSessionManager,
        response_timeout_sec: float = 30.0,
        max_tweets: int = 20,
        provider_circuit: ProviderCircuitBreaker | None = None,
    ) -> None:
        self.session_manager = session_manager
        self.response_timeout_sec = max(float(response_timeout_sec), 1.0)
        self.max_tweets = max(int(max_tweets), 1)
        self.provider_circuit = provider_circuit

    async def astart(self) -> None:
        await self.session_manager.start()

    async def aclose(self) -> None:
        await self.session_manager.aclose()

    async def search_tweets(self, query: str, max_results: int = 20) -> list[str]:
        if self.provider_circuit is not None and self.provider_circuit.get("twitter") is not None:
            logger.info("sentiment.twitter_circuit_open", provider="twitter")
            return []

        query_text = str(query or "").strip()
        if not query_text:
            return []

        page = await self.session_manager.get_page()
        url = f"https://twitter.com/search?q={quote_plus(query_text)}&f=live"
        await page.goto(url, wait_until="domcontentloaded", timeout=int(self.response_timeout_sec * 1000))
        await self.session_manager.ensure_auth()

        candidates: list[str] = []
        selectors = [
            "article [data-testid='tweetText']",
            "article div[lang]",
            "[data-testid='tweetText']",
            "article",
        ]
        for selector in selectors:
            try:
                locator = page.locator(selector)
                texts = await locator.evaluate_all(
                    "nodes => nodes.map(node => (node.innerText || '').trim()).filter(Boolean)",
                )
                for text in texts or []:
                    if isinstance(text, str):
                        cleaned = text.strip()
                        if cleaned and cleaned not in candidates:
                            candidates.append(cleaned)
                            if len(candidates) >= max_results:
                                return candidates[:max_results]
            except Exception as exc:
                logger.debug("sentiment.twitter_selector_failed", selector=selector, error=str(exc))

        if not candidates:
            try:
                body = await page.locator("body").inner_text(timeout=int(self.response_timeout_sec * 1000))
                for line in (segment.strip() for segment in body.splitlines()):
                    if len(line) >= 40 and line not in candidates:
                        candidates.append(line)
                        if len(candidates) >= max_results:
                            break
            except Exception as exc:
                logger.warning("sentiment.twitter_body_extract_failed", error=str(exc))

        return candidates[:max_results]