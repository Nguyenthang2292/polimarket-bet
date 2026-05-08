from __future__ import annotations

import logging
import time
from datetime import datetime, timezone
from typing import Any

import httpx

from src.btc_auto.market_signal_models import ProbabilitySample

_LOGGER = logging.getLogger(__name__)

_IGNORED = object()


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


# ---------------------------------------------------------------------------
# CLOB Order Book Source
# ---------------------------------------------------------------------------


class OrderBookSource:
    def __init__(self, clob_base_url: str) -> None:
        self._base = clob_base_url.rstrip("/")
        self._cache: dict[str, tuple[float, Any]] = {}

    async def fetch_book(
        self,
        client: httpx.AsyncClient,
        token_id: str | None,
        cache_seconds: float = 3.0,
        timeout: float = 3.0,
    ) -> dict[str, Any] | None:
        if not token_id:
            return None
        now_ts = time.monotonic()
        cached = self._cache.get(token_id)
        if cached is not None and now_ts - cached[0] < cache_seconds:
            return cached[1]

        try:
            response = await client.get(
                f"{self._base}/book",
                params={"token_id": token_id},
                timeout=timeout,
            )
            response.raise_for_status()
            book = response.json()
        except Exception as exc:
            raise RuntimeError(f"CLOB /book failed for token_id={token_id}: {exc}") from exc

        if isinstance(book, dict):
            self._cache[token_id] = (now_ts, book)
            return book
        raise RuntimeError(f"CLOB /book returned invalid payload for token_id={token_id}")


# ---------------------------------------------------------------------------
# Probability Sample Buffer
# ---------------------------------------------------------------------------


class ProbabilitySampleBuffer:
    def __init__(self, max_per_market: int = 120) -> None:
        self._max = max_per_market
        self._buffers: dict[str, list[ProbabilitySample]] = {}

    def record(self, sample: ProbabilitySample) -> None:
        buf = self._buffers.setdefault(sample.market_id, [])
        buf.append(sample)
        while len(buf) > self._max:
            buf.pop(0)

    def samples(self, market_id: str) -> list[ProbabilitySample]:
        return list(self._buffers.get(market_id, []))

    def trim(self, max_age_seconds: float) -> None:
        cutoff = _utc_now().timestamp() - max_age_seconds
        for buf in self._buffers.values():
            while buf and buf[0].timestamp.timestamp() < cutoff:
                buf.pop(0)


# ---------------------------------------------------------------------------
# Deribit Options Source
# ---------------------------------------------------------------------------


class DeribitSource:
    def __init__(self) -> None:
        self._cache: tuple[float, dict[str, float | None] | None] = (0.0, None)

    async def fetch_pcr(
        self,
        client: httpx.AsyncClient,
        cache_seconds: float = 300.0,
        max_days_to_expiry: int = 2,
        timeout: float = 5.0,
    ) -> tuple[float | None, float | None]:
        now_ts = time.monotonic()
        if now_ts - self._cache[0] < cache_seconds and self._cache[1] is not None:
            cached = self._cache[1]
            return cached.get("pcr"), cached.get("oi")

        try:
            url = "https://www.deribit.com/api/v2/public/get_book_summary_by_currency"
            params = {
                "currency": "BTC",
                "kind": "option",
            }
            response = await client.get(url, params=params, timeout=timeout)
            response.raise_for_status()
            data = response.json()
        except Exception:
            return None, None

        now = _utc_now()
        cutoff_ts = now.timestamp() + float(max_days_to_expiry) * 86400.0

        call_oi = 0.0
        put_oi = 0.0
        items = data.get("result") if isinstance(data, dict) else None
        if not isinstance(items, list):
            return None, None

        for entry in items:
            if not isinstance(entry, dict):
                continue
            expiry_s = _deribit_expiry_timestamp(entry)
            if expiry_s is None:
                continue
            if expiry_s > cutoff_ts:
                continue

            opt_type = _deribit_option_type(entry)
            oi = _coerce_float(entry.get("open_interest") or entry.get("open_interest_usd"), 0.0)
            if opt_type == "call":
                call_oi += oi
            elif opt_type == "put":
                put_oi += oi

        total_oi = call_oi + put_oi
        if call_oi <= 0:
            pcr = None
        else:
            pcr = put_oi / call_oi

        result = {"pcr": pcr, "oi": total_oi}
        self._cache = (now_ts, result)
        return pcr, total_oi


def _coerce_float(value: Any, default: float) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return float(default)


def _deribit_expiry_timestamp(entry: dict[str, Any]) -> float | None:
    raw_expiry = entry.get("expiration_timestamp") or entry.get("expiration_timestamp_ms")
    if raw_expiry is not None:
        expiry = _coerce_float(raw_expiry, 0.0)
        if expiry > 0.0:
            return expiry / 1000.0 if expiry > 1e12 else expiry

    instrument_name = str(entry.get("instrument_name", "")).strip().upper()
    parts = instrument_name.split("-")
    if len(parts) < 4:
        return None
    try:
        expiry_dt = datetime.strptime(parts[1], "%d%b%y").replace(tzinfo=timezone.utc)
    except ValueError:
        return None
    return expiry_dt.timestamp()


def _deribit_option_type(entry: dict[str, Any]) -> str:
    raw_type = str(entry.get("option_type", "")).strip().lower()
    if raw_type in {"call", "put"}:
        return raw_type

    instrument_name = str(entry.get("instrument_name", "")).strip().upper()
    suffix = instrument_name.rsplit("-", 1)[-1]
    if suffix == "C":
        return "call"
    if suffix == "P":
        return "put"
    return ""


# ---------------------------------------------------------------------------
# Fear & Greed Source
# ---------------------------------------------------------------------------


class FearGreedSource:
    def __init__(self) -> None:
        self._cache: tuple[float, float | None] = (0.0, None)

    async def fetch_index(
        self,
        client: httpx.AsyncClient,
        cache_seconds: float = 900.0,
        timeout: float = 5.0,
    ) -> float | None:
        now_ts = time.monotonic()
        if now_ts - self._cache[0] < cache_seconds:
            return self._cache[1]

        try:
            url = "https://api.alternative.me/fng/"
            response = await client.get(url, params={"limit": "1"}, timeout=timeout)
            response.raise_for_status()
            data = response.json()
        except Exception:
            return self._cache[1]

        entries = data.get("data") if isinstance(data, dict) else None
        if not isinstance(entries, list) or not entries:
            return self._cache[1]

        entry = entries[0]
        if not isinstance(entry, dict):
            return self._cache[1]

        try:
            value = float(entry.get("value", 50))
        except (TypeError, ValueError):
            value = 50.0

        self._cache = (now_ts, value)
        return value
