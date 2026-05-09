from __future__ import annotations



from dataclasses import dataclass

from datetime import datetime, timezone

from decimal import Decimal

from typing import Any, Literal, Protocol, cast



from src.execution.order_builder import LimitOrderRequest



def _utc_now() -> datetime:
    return datetime.now(timezone.utc)



def _to_decimal(value: object) -> object:
    if isinstance(value, float):
        return Decimal(str(value))
    if isinstance(value, dict):
        dict_value = cast(dict[object, object], value)
        return {str(key): _to_decimal(inner) for key, inner in dict_value.items()}
    if isinstance(value, list):
        list_value = cast(list[object], value)
        return [_to_decimal(item) for item in list_value]
    return value



@dataclass(slots=True)
class Position:
    market_id: str
    outcome: Literal["YES", "NO"]
    amount_usdc: float
    entry_price: float
    closes_at: datetime
    order_id: str
    status: Literal["PENDING", "MATCHED", "SETTLED", "CANCELLED"]



def _coerce_position_result(value: object) -> Position | None:
    if isinstance(value, BaseException):
        return None
    return cast(Position, value)



class _CLOBClientLike(Protocol):
    async def post_signed_order(
        self,
        payload: Any,
        order_type: str = "GTC",
        post_only: bool = False,
        idempotency_key: str | None = None,
    ) -> Any: ...

    async def cancel_all(self) -> Any: ...



class _OrderBuilderLike(Protocol):
    def build_limit_order(self, request: LimitOrderRequest) -> Any: ...



__all__ = ["Position", "_CLOBClientLike", "_OrderBuilderLike", "_utc_now", "_to_decimal", "_coerce_position_result"]

