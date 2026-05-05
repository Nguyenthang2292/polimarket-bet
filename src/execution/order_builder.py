from __future__ import annotations

from dataclasses import asdict, dataclass, is_dataclass
from decimal import Decimal, ROUND_DOWN
from typing import Any, Literal, cast

from py_clob_client_v2.client import ClobClient  # type: ignore
from py_clob_client_v2.clob_types import ApiCreds, OrderArgs, PartialCreateOrderOptions, RoundConfig  # type: ignore
from py_clob_client_v2.order_builder import builder as sdk_order_builder_module  # type: ignore
from py_clob_client_v2.order_builder.constants import BUY, SELL  # type: ignore
import structlog

logger = structlog.get_logger()

__all__ = [
    "OrderBuilderError",
    "LimitOrderRequest",
    "SignedOrderBuilder",
    "normalize_buy_size_for_price",
]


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
    """Build signed EIP-712 orders using py-clob-client-v2."""

    _BUY_SIZE_MAX_DECIMALS = 4
    _BUY_AMOUNT_MAX_DECIMALS = 2
    _SELL_SIZE_MAX_DECIMALS = 2
    _SELL_AMOUNT_MAX_DECIMALS = 4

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
        """Install rounding adaptation for py-clob-client-v2.

        CLOB validates BUY amount precision as size=shares and amount=notional.
        Some older SDK builds can ship inverted RoundConfig values; normalize the
        effective config per call instead of trusting global package state.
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

                if size_precision > amount_precision:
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
        size_val = int(round_config.size)
        amount_val = int(round_config.amount)
        normalized = side.strip().upper()
        if normalized in ("BUY", "YES", "NO", "DOWN"):
            # BUY: shares (size) need up to 4 decimals; notional (amount) up to 2.
            return RoundConfig(
                price=int(round_config.price),
                size=min(max(size_val, amount_val), SignedOrderBuilder._BUY_SIZE_MAX_DECIMALS),
                amount=min(min(size_val, amount_val), SignedOrderBuilder._BUY_AMOUNT_MAX_DECIMALS),
            )
        if normalized == "SELL":
            # SELL: shares output (size) up to 2 decimals; notional (amount) up to 4.
            return RoundConfig(
                price=int(round_config.price),
                size=min(min(size_val, amount_val), SignedOrderBuilder._SELL_SIZE_MAX_DECIMALS),
                amount=min(max(size_val, amount_val), SignedOrderBuilder._SELL_AMOUNT_MAX_DECIMALS),
            )
        return round_config

    def build_limit_order(self, request: LimitOrderRequest) -> dict[str, Any]:
        if request.price <= 0:
            raise OrderBuilderError("Order price must be greater than 0.")
        if request.size <= 0:
            raise OrderBuilderError("Order size must be greater than 0.")

        client_side = self._map_side(request.side)
        normalized_price = self._normalize_price(request.price, request.tick_size)
        normalized_size = self._normalize_size_for_price(
            size=request.size,
            price=normalized_price,
            tick_size=request.tick_size,
            side=str(client_side),
        )
        if normalized_size <= 0:
            raise OrderBuilderError("Order size is too small after CLOB precision normalization.")

        try:
            signed_order = self._client.create_order(
                OrderArgs(
                    token_id=request.token_id,
                    side=client_side,
                    price=normalized_price,
                    size=normalized_size,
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

        return signed_order

    def build_order(self, request: LimitOrderRequest) -> dict[str, Any]:
        return self.build_limit_order(request)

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
    def _normalize_size_for_price(*, size: float, price: float, tick_size: str, side: str) -> float:
        try:
            size_value = Decimal(str(size))
            price_value = Decimal(str(price))
        except Exception:
            raise OrderBuilderError("Invalid order size or price.")

        if size_value <= 0 or price_value <= 0:
            return 0.0

        tick = SignedOrderBuilder._safe_tick_decimal(tick_size)
        price_decimals = max(-SignedOrderBuilder._decimal_exponent(tick), 1)
        normalized_side = str(side or "").strip().upper()

        if normalized_side == "BUY":
            size_precision = min(price_decimals + 2, SignedOrderBuilder._BUY_SIZE_MAX_DECIMALS)
            size_step = SignedOrderBuilder._compute_buy_size_step(
                price=price_value,
                price_decimals=price_decimals,
                size_precision=size_precision,
            )
            return float(SignedOrderBuilder._floor_to_step(size_value, size_step, size_precision))

        if normalized_side == "SELL":
            # py-clob-client-v2 rounds SELL maker share size to 2 decimals for all
            # supported tick sizes. Mirror that before signing so caller-visible
            # order args match the eventual maker/taker ratio.
            return float(size_value.quantize(Decimal("0.01"), rounding=ROUND_DOWN))

        return float(size_value)

    @staticmethod
    def _safe_tick_decimal(tick_size: str) -> Decimal:
        try:
            tick = Decimal(str(tick_size).strip())
        except Exception:
            return Decimal("0.01")
        if tick <= 0:
            return Decimal("0.01")
        return tick

    @staticmethod
    def _decimal_exponent(value: Decimal) -> int:
        exponent = value.as_tuple().exponent
        return exponent if isinstance(exponent, int) else 0

    @staticmethod
    def _compute_buy_size_step(*, price: Decimal, price_decimals: int, size_precision: int) -> Decimal:
        scale = 10**price_decimals
        price_units = int((price * Decimal(scale)).to_integral_value(rounding=ROUND_DOWN))
        divisor = 10 ** (price_decimals + size_precision - 2)
        step_units = divisor // SignedOrderBuilder._gcd(max(price_units, 1), divisor)
        return Decimal(step_units) / Decimal(10**size_precision)

    @staticmethod
    def _gcd(left: int, right: int) -> int:
        while right:
            left, right = right, left % right
        return abs(left)

    @staticmethod
    def _floor_to_step(value: Decimal, step: Decimal, precision: int) -> Decimal:
        if value <= 0 or step <= 0:
            return Decimal("0")
        units = (value / step).to_integral_value(rounding=ROUND_DOWN)
        return (units * step).quantize(Decimal(1).scaleb(-precision), rounding=ROUND_DOWN)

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

        if is_dataclass(signed_order) and not isinstance(signed_order, type):
            return cast(dict[str, Any], asdict(signed_order))

        dict_method = getattr(signed_order, "dict", None)
        if callable(dict_method):
            payload = dict_method()
            if isinstance(payload, dict):
                return cast(dict[str, Any], payload)

        raise OrderBuilderError(
            f"Unsupported SDK signed order payload type: {type(signed_order).__name__}",
        )


def normalize_buy_size_for_price(size: float, price: float, tick_size: str = "0.01") -> float:
    """Normalize a BUY size to an exchange-safe step and precision (caps at 4 decimals).

    This mirrors `SignedOrderBuilder._normalize_size_for_price` for BUY and
    exposes a small helper so other modules (e.g., hedge) can pre-normalize
    sizes to match what will be submitted to the exchange.
    """
    try:
        size_value = Decimal(str(size))
        price_value = Decimal(str(price))
    except Exception:
        raise OrderBuilderError("Invalid order size or price.")

    if size_value <= 0 or price_value <= 0:
        return 0.0

    tick = SignedOrderBuilder._safe_tick_decimal(tick_size)
    price_decimals = max(-SignedOrderBuilder._decimal_exponent(tick), 1)
    size_precision = min(price_decimals + 2, SignedOrderBuilder._BUY_SIZE_MAX_DECIMALS)
    size_step = SignedOrderBuilder._compute_buy_size_step(
        price=price_value,
        price_decimals=price_decimals,
        size_precision=size_precision,
    )
    return float(SignedOrderBuilder._floor_to_step(size_value, size_step, size_precision))
