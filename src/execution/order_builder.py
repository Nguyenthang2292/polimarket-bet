from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, ROUND_DOWN
from typing import Any, Literal, cast

from py_clob_client.client import ClobClient  # type: ignore
from py_clob_client.clob_types import ApiCreds, OrderArgs, PartialCreateOrderOptions, RoundConfig  # type: ignore
from py_clob_client.order_builder import builder as sdk_order_builder_module  # type: ignore
from py_clob_client.order_builder.constants import BUY, SELL  # type: ignore
import structlog

logger = structlog.get_logger()


class OrderBuilderError(Exception):
    """Raised when building a signed order fails."""


@dataclass(frozen=True)
class LimitOrderRequest:
    token_id: str
    side: str
    price: float
    size: float
    tick_size: str = "0.01"
    neg_risk: bool = False


TickSizeLiteral = Literal["0.1", "0.01", "0.001", "0.0001"]


class SignedOrderBuilder:
    """Build signed EIP-712 orders using py-clob-client."""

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
    ):
        self._apply_sdk_rounding_compat_patch()

        creds = ApiCreds(
            api_key=api_key,
            api_secret=api_secret,
            api_passphrase=api_passphrase,
        )
        self._client = ClobClient(
            host=host,
            chain_id=chain_id,
            key=private_key,
            creds=creds,
            signature_type=signature_type,
            funder=funder_address,
        )

    @staticmethod
    def _apply_sdk_rounding_compat_patch() -> None:
        """Patch legacy SDK rounding config to match current CLOB precision rules.

        Some py-clob-client versions keep BUY rounding as size=2, amount>2.
        Current CLOB validation expects maker amount precision=2 and taker
        amount precision=price_precision+2 (e.g. 4 for tick_size 0.01).
        """

        config = getattr(sdk_order_builder_module, "ROUNDING_CONFIG", None)
        if not isinstance(config, dict):
            return

        patched_ticks: list[str] = []
        for tick, raw_cfg in list(config.items()):
            if not isinstance(raw_cfg, RoundConfig):
                continue

            # Legacy pattern seen in older SDKs: size fixed at 2 while amount
            # scales with tick precision (3/4/5/6). Swap to modern semantics.
            if int(raw_cfg.size) == 2 and int(raw_cfg.amount) > 2:
                config[tick] = RoundConfig(
                    price=int(raw_cfg.price),
                    size=int(raw_cfg.amount),
                    amount=2,
                )
                patched_ticks.append(str(tick))

        if patched_ticks:
            logger.warning("clob.order_builder.rounding_config_compat_patch", ticks=patched_ticks)

    def build_limit_order(self, request: LimitOrderRequest) -> dict[str, Any]:
        if request.price <= 0:
            raise OrderBuilderError("Order price must be greater than 0.")
        if request.size <= 0:
            raise OrderBuilderError("Order size must be greater than 0.")

        client_side = self._map_side(request.side)
        normalized_price = self._normalize_price(request.price, request.tick_size)

        try:
            signed_order = self._client.create_order(
                OrderArgs(
                    token_id=request.token_id,
                    side=client_side,
                    price=normalized_price,
                    size=request.size,
                ),
                options=PartialCreateOrderOptions(
                    tick_size=self._normalize_tick_size(request.tick_size),
                    neg_risk=request.neg_risk,
                ),
            )
        except Exception as exc:  # pragma: no cover - upstream SDK exceptions vary
            raise OrderBuilderError(f"Failed to build signed order: {exc}") from exc

        signed_order = self._normalize_signed_order(signed_order)

        if "signature" not in signed_order:
            raise OrderBuilderError("SDK returned unsigned order payload.")
        if "feeRateBps" not in signed_order:
            raise OrderBuilderError("SDK order payload missing feeRateBps.")

        return signed_order

    @staticmethod
    def _map_side(side: str):
        normalized = side.strip().upper()
        # YES/NO represent which token to buy in prediction markets.
        # A bearish entry buys NO token (still BUY side), not SELL.
        if normalized in {"BUY", "YES", "NO", "DOWN"}:
            return BUY
        if normalized in {"SELL"}:
            return SELL
        raise OrderBuilderError(f"Unsupported side: {side}")

    @staticmethod
    def _normalize_price(price: float, tick_size: str) -> float:
        tick = Decimal(tick_size)
        value = Decimal(str(price))
        normalized = value.quantize(tick, rounding=ROUND_DOWN)
        return float(normalized)

    @staticmethod
    def _normalize_tick_size(tick_size: str) -> TickSizeLiteral:
        normalized = str(tick_size).strip()
        if normalized in {"0.1", "0.01", "0.001", "0.0001"}:
            return cast(TickSizeLiteral, normalized)
        return "0.01"

    @staticmethod
    def _normalize_signed_order(signed_order: object) -> dict[str, Any]:
        if isinstance(signed_order, dict):
            return cast(dict[str, Any], signed_order)

        dict_method = getattr(signed_order, "dict", None)
        if callable(dict_method):
            payload = dict_method()
            if isinstance(payload, dict):
                return cast(dict[str, Any], payload)

        raise OrderBuilderError(
            f"Unsupported SDK signed order payload type: {type(signed_order).__name__}",
        )
