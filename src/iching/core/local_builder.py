"""
Public local interface for offline hexagram build.
"""

from __future__ import annotations

from datetime import datetime

from src.iching.core.calendar_resolver import resolve
from src.iching.core.data_models import IChingResult
from src.iching.core.hexagram_builder import HexagramInput, build


def an_que(
    lines: list[int],
    moving: list[bool],
    dt: datetime | None = None,
) -> IChingResult:
    nhat_can, nhat_chi, nguyet_chi, _ = resolve(dt)
    inp = HexagramInput(
        lines=lines,
        moving=moving,
        nhat_can=nhat_can,
        nhat_chi=nhat_chi,
        nguyet_chi=nguyet_chi,
    )
    return build(inp)


def an_que_from_canchi(
    lines: list[int],
    moving: list[bool],
    nhat_can: str,
    nhat_chi: str,
    nguyet_chi: str,
) -> IChingResult:
    inp = HexagramInput(
        lines=lines,
        moving=moving,
        nhat_can=nhat_can,
        nhat_chi=nhat_chi,
        nguyet_chi=nguyet_chi,
    )
    return build(inp)

