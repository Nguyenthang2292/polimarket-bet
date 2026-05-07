from __future__ import annotations

from typing import Any, Protocol, runtime_checkable


@runtime_checkable
class TwitterLike(Protocol):
    async def astart(self) -> None: ...

    async def aclose(self) -> None: ...

    async def search_tweets(self, query: str, max_results: int = 20) -> list[str]: ...


@runtime_checkable
class RedditLike(Protocol):
    async def astart(self) -> None: ...

    async def aclose(self) -> None: ...

    async def search_posts(self, query: str, max_results: int = 20) -> list[str]: ...


@runtime_checkable
class RSSLike(Protocol):
    async def astart(self) -> None: ...

    async def aclose(self) -> None: ...

    async def search_items(self, query: str, max_results: int = 15) -> list[str]: ...


@runtime_checkable
class GeminiLike(Protocol):
    async def complete(self, prompt: str) -> str: ...


@runtime_checkable
class ComprehendLike(Protocol):
    def analyze_sentiment_batch(self, texts: list[str]) -> list[Any]: ...