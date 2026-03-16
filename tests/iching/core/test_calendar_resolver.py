from __future__ import annotations

from datetime import datetime

from src.iching.core.calendar_resolver import resolve


def test_resolve_returns_four_strings() -> None:
    result = resolve(datetime(2026, 3, 16, 12, 0, 0))
    assert len(result) == 4
    assert all(isinstance(s, str) for s in result)


def test_nguyet_lenh_thang_mao_march() -> None:
    _, _, nguyet_chi, _ = resolve(datetime(2026, 3, 16, 12, 0, 0))
    assert nguyet_chi == "mao"

