from __future__ import annotations

import time
from typing import Callable


class BudgetExhaustedError(TimeoutError):
    """Raised when the end-to-end deadline has no usable time left."""


class BudgetManager:
    def __init__(
        self,
        *,
        global_deadline_ms: int = 20_000,
        headroom_ms: int = 2_000,
        time_source: Callable[[], float] | None = None,
    ) -> None:
        self._time_source = time_source or time.monotonic
        self._global_deadline_ms = max(int(global_deadline_ms), 1)
        self._headroom_ms = max(int(headroom_ms), 0)
        self._started_at = self._time_source()

    def elapsed_ms(self) -> int:
        return int((self._time_source() - self._started_at) * 1000)

    def remaining_ms(self) -> int:
        return max(self._global_deadline_ms - self.elapsed_ms(), 0)

    def remaining_seconds(self) -> float:
        return self.remaining_ms() / 1000.0

    def allocate(self, *, max_stage_ms: int, min_stage_ms: int = 100) -> float:
        remaining_ms = self.remaining_ms() - self._headroom_ms
        stage_ms = min(max(int(max_stage_ms), 1), remaining_ms)
        if stage_ms < min_stage_ms:
            raise BudgetExhaustedError(
                f"Provider mesh budget exhausted: remaining={self.remaining_ms()}ms",
            )
        return stage_ms / 1000.0
