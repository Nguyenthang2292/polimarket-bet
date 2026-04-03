from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Literal

BASE_TRENDS_URL = 'https://trends.google.com/trends'
TrendMode = Literal['auto', 'alpha', 'non-alpha']


def _split_bracketed_list(value: object) -> list[str]:
    return str(value).replace('[', '').replace(']', '').split(',')


def _unix_to_datetime_utc(value: Any) -> datetime:
    return datetime.fromtimestamp(float(value), tz=timezone.utc)


def _first_non_empty(*values: Any) -> Any:
    for value in values:
        if value not in (None, '', [], {}):
            return value
    return None
