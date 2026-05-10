from __future__ import annotations

from contextvars import ContextVar, Token


_CALL_SOURCE: ContextVar[str] = ContextVar("enrichment_call_source", default="unspecified")


def current_call_source() -> str:
    return _CALL_SOURCE.get()


def set_call_source(source: str | None) -> Token[str]:
    normalized = (source or "unspecified").strip() or "unspecified"
    return _CALL_SOURCE.set(normalized)


def reset_call_source(token: Token[str]) -> None:
    _CALL_SOURCE.reset(token)
