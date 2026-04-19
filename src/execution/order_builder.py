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
        """Install side-aware rounding adaptation for py-clob-client.

        CLOB validates payload precision asymmetrically by side. Older/newer SDK
        variants may encode this differently in RoundConfig. Instead of mutating
        global ROUNDING_CONFIG (which can break SELL while fixing BUY, or vice
        versa), adapt the effective RoundConfig per call side.
        """
        rounding_config = getattr(sdk_order_builder_module, "ROUNDING_CONFIG", None)
        patched_ticks: list[str] = []
        if isinstance(rounding_config, dict):
            for tick_size, config in list(rounding_config.items()):
                if not isinstance(config, RoundConfig):
                    continue
                price_precision = int(config.price)
                size_precision = int(config.size)
                amount_precision = int(config.amount)

                # Legacy SDK values can be inverted (size lower precision than amount).
                # Normalize to BUY-friendly baseline: size=max, amount=min.
                if size_precision < amount_precision:
                    rounding_config[tick_size] = RoundConfig(
                        price=price_precision,
                        size=amount_precision,
                        amount=size_precision,
                    )
                    patched_ticks.append(str(tick_size))
        if patched_ticks:
            logger.warning(
                "clob.order_builder.legacy_rounding_config_patched",
                ticks=patched_ticks,
            )

        order_builder_cls = getattr(sdk_order_builder_module, "OrderBuilder", None)
        if order_builder_cls is None:
            return

        original_get_order_amounts = getattr(order_builder_cls, "get_order_amounts", None)
        original_get_market_order_amounts = getattr(order_builder_cls, "get_market_order_amounts", None)
        if not callable(original_get_order_amounts) or not callable(original_get_market_order_amounts):
            return

        if bool(getattr(original_get_order_amounts, "_btca_side_aware_patch", False)):
            return

        def _patched_get_order_amounts(self: object, side: str, size: float, price: float, round_config: RoundConfig):
            adapted = SignedOrderBuilder.coerce_round_config_for_side(round_config, side)
            return original_get_order_amounts(self, side, size, price, adapted)

        def _patched_get_market_order_amounts(
            self: object,
            side: str,
            amount: float,
            price: float,
            round_config: RoundConfig,
        ):
            adapted = SignedOrderBuilder.coerce_round_config_for_side(round_config, side)
            return original_get_market_order_amounts(self, side, amount, price, adapted)

        setattr(_patched_get_order_amounts, "_btca_side_aware_patch", True)
        setattr(_patched_get_market_order_amounts, "_btca_side_aware_patch", True)

        setattr(order_builder_cls, "get_order_amounts", _patched_get_order_amounts)
        setattr(order_builder_cls, "get_market_order_amounts", _patched_get_market_order_amounts)
        logger.warning("clob.order_builder.rounding_config_side_aware_patch_installed")

    @staticmethod
    def coerce_round_config_for_side(round_config: RoundConfig, side: str) -> RoundConfig:
        maker_precision = min(int(round_config.size), int(round_config.amount))
        taker_precision = max(int(round_config.size), int(round_config.amount))
        side_text = str(side).strip().upper()

        if side_text == str(BUY).upper():
            # BUY should encode maker (quote/notional) at lower precision,
            # taker (shares) at higher precision.
            return RoundConfig(
                price=int(round_config.price),
                size=taker_precision,
                amount=maker_precision,
            )

        if side_text == str(SELL).upper():
            # SELL should encode maker (shares) at lower precision,
            # taker (quote/notional) at higher precision.
            return RoundConfig(
                price=int(round_config.price),
                size=maker_precision,
                amount=taker_precision,
            )

        return round_config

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
