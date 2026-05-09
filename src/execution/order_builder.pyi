from dataclasses import dataclass
from typing import Any, Literal

TickSizeLiteral = Literal["0.1", "0.01", "0.001", "0.0001"]

class OrderBuilderError(Exception):
    """Raised when building a signed order fails."""

@dataclass(frozen=True)
class LimitOrderRequest:
    token_id: str
    side: str
    price: float
    size: float
    tick_size: str
    neg_risk: bool

@dataclass(frozen=True)
class MarketOrderRequest:
    token_id: str
    side: str
    amount_usdc: float
    price: float
    tick_size: str
    neg_risk: bool

class SignedOrderBuilder:
    def __init__(
        self,
        host: str,
        chain_id: int,
        private_key: str,
        api_key: str,
        api_secret: str,
        api_passphrase: str,
        signature_type: int,
        funder_address: str,
    ) -> None: ...
    def build_limit_order(self, request: LimitOrderRequest) -> dict[str, Any]: ...
    def build_order(self, request: LimitOrderRequest) -> dict[str, Any]: ...
    def build_market_order(self, request: MarketOrderRequest) -> dict[str, Any]: ...

def normalize_buy_size_for_price(
    size: float, price: float, tick_size: str = "0.01"
) -> float: ...

__all__ = [
    "OrderBuilderError",
    "LimitOrderRequest",
    "MarketOrderRequest",
    "SignedOrderBuilder",
    "normalize_buy_size_for_price",
]
