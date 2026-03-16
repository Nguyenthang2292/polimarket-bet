from __future__ import annotations

from datetime import datetime

from src.iching.core.data_models import IChingResult
from src.iching.core.local_builder import an_que


def test_an_que_returns_result() -> None:
    result = an_que(
        lines=[1, 1, 1, 1, 1, 1],
        moving=[False, False, False, False, False, False],
        dt=datetime(2026, 3, 16, 12, 0, 0),
    )
    assert isinstance(result, IChingResult)
    assert len(result.que_phai) == 6
    assert len(result.que_trai) == 6


def test_an_que_preserves_moving_flags() -> None:
    result = an_que(
        lines=[1, 0, 1, 1, 0, 1],
        moving=[False, True, False, False, False, True],
        dt=datetime(2026, 3, 16, 12, 0, 0),
    )
    assert result.que_phai[1].is_dong is True
    assert result.que_phai[5].is_dong is True

