from datetime import datetime, timezone
from enum import Enum


class ExitReason(str, Enum):
    TIME_EXIT = "TIME_EXIT"
    PROFIT_EXIT = "PROFIT_EXIT"
    SAFETY_EXIT = "SAFETY_EXIT"


class PositionManager:
    def __init__(self, resolve_buffer_hours: float = 2.0):
        self.resolve_buffer_hours = resolve_buffer_hours

    def should_exit(self, position, current_price: float, profit_target_pct: float) -> ExitReason | None:
        now = datetime.now(timezone.utc)
        resolve_time = position.resolve_time
        if resolve_time.tzinfo is None:
            resolve_time = resolve_time.replace(tzinfo=timezone.utc)

        hours_to_resolve = (resolve_time - now).total_seconds() / 3600
        if hours_to_resolve <= self.resolve_buffer_hours:
            return ExitReason.TIME_EXIT

        if position.entry_price > 0:
            gain_pct = (current_price - position.entry_price) / position.entry_price * 100
            if gain_pct >= profit_target_pct:
                return ExitReason.PROFIT_EXIT

        return None
