from __future__ import annotations

from datetime import date, datetime
from typing import Literal, overload


DateLike = date | datetime
SolarTerm = tuple[str, int, datetime]


class EACal:
    def __init__(self, *, zh_s: bool = False, zh_t: bool = False, ja: bool = False, ko: bool = False, vi: bool = False) -> None: ...

    def get_annual_solar_terms(
        self,
        year: int,
        boundary_previous: bool = False,
        boundary_following: bool = False,
    ) -> list[SolarTerm]: ...

    def get_cycle_day(self, dt: DateLike) -> str: ...

    @overload
    def get_cycle_ymd(self, dt: DateLike, id: Literal[False] = False) -> tuple[str, str, str]: ...

    @overload
    def get_cycle_ymd(self, dt: DateLike, id: Literal[True]) -> tuple[int, int, int]: ...
