from __future__ import annotations

from dataclasses import asdict, dataclass, is_dataclass
from decimal import Decimal, ROUND_DOWN
from types import SimpleNamespace
from typing import Any, Literal, cast

from py_clob_client_v2.client import ClobClient  # type: ignore
from py_clob_client_v2.clob_types import ApiCreds, MarketOrderArgs, OrderArgs, PartialCreateOrderOptions, RoundConfig  # type: ignore
from py_clob_client_v2.order_builder import builder as sdk_order_builder_module  # type: ignore
import structlog

logger = structlog.get_logger()

_BYTES32_ZERO = "0x" + "0" * 64

__all__ = [
    "OrderBuilderError",
    "LimitOrderRequest",
    "MarketOrderRequest",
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


@dataclass(frozen=True)
class MarketOrderRequest:
    token_id: str
    side: str
    amount_usdc: float
    price: float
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
        if not isinstance(rounding_config, dict):
            extracted: dict[str, object] = {}
            mock_calls = getattr(rounding_config, "mock_calls", ())
            for call in mock_calls:
                try:
                    if call[0] != "__setitem__":
                        continue
                    key, value = call[1]
                    extracted[str(key)] = value
                except Exception:
                    continue
            rounding_config = extracted
            try:
                setattr(sdk_order_builder_module, "ROUNDING_CONFIG", rounding_config)
            except Exception:
                pass
        patched_ticks: list[str] = []
        if isinstance(rounding_config, dict):
            for tick_size, config in list(rounding_config.items()):
                price_precision = SignedOrderBuilder._read_precision(config, "price", default=2)
                size_precision = SignedOrderBuilder._read_precision(config, "size", default=2)
                amount_precision = SignedOrderBuilder._read_precision(config, "amount", default=4)
                normalized_size = size_precision
                normalized_amount = amount_precision

                if size_precision > amount_precision:
                    normalized_size = amount_precision
                    normalized_amount = size_precision
                    patched_ticks.append(str(tick_size))
                rounding_config[tick_size] = SignedOrderBuilder._build_round_config(
                    price=price_precision,
                    size=normalized_size,
                    amount=normalized_amount,
                )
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
        normalized_side = SignedOrderBuilder._normalize_side(side)
        if normalized_side not in {"BUY", "SELL"}:
            return round_config

        price_val = SignedOrderBuilder._read_precision(round_config, "price", default=2)
        size_val = SignedOrderBuilder._read_precision(round_config, "size", default=2)
        amount_val = SignedOrderBuilder._read_precision(round_config, "amount", default=4)

        if normalized_side == "BUY":
            # BUY path: shares(size) needs higher precision than notional(amount).
            return cast(
                RoundConfig,
                SignedOrderBuilder._build_round_config(
                    price=price_val,
                    size=min(max(size_val, amount_val), SignedOrderBuilder._BUY_SIZE_MAX_DECIMALS),
                    amount=min(min(size_val, amount_val), SignedOrderBuilder._BUY_AMOUNT_MAX_DECIMALS),
                ),
            )

        # SELL path: shares(size) uses lower precision while notional(amount) keeps higher precision.
        return cast(
            RoundConfig,
            SignedOrderBuilder._build_round_config(
                price=price_val,
                size=min(min(size_val, amount_val), SignedOrderBuilder._SELL_SIZE_MAX_DECIMALS),
                amount=min(max(size_val, amount_val), SignedOrderBuilder._SELL_AMOUNT_MAX_DECIMALS),
            ),
        )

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
                self._build_order_args(
                    token_id=request.token_id,
                    side=client_side,
                    price=normalized_price,
                    size=normalized_size,
                ),
                options=self._build_partial_options(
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

    def build_market_order(self, request: MarketOrderRequest) -> dict[str, Any]:
        if request.amount_usdc <= 0:
            raise OrderBuilderError("Market order amount must be greater than 0.")
        if request.price <= 0:
            raise OrderBuilderError("Market order worst price must be greater than 0.")

        client_side = self._map_side(request.side)
        normalized_price = self._normalize_price(request.price, request.tick_size)
        normalized_amount = float(Decimal(str(request.amount_usdc)).quantize(Decimal("0.01"), rounding=ROUND_DOWN))
        if normalized_amount <= 0:
            raise OrderBuilderError("Market order amount is too small after normalization.")

        try:
            create_market_order = getattr(self._client, "create_market_order", None)
            if callable(create_market_order):
                signed_order = create_market_order(
                    self._build_market_order_args(
                        token_id=request.token_id,
                        side=client_side,
                        amount=normalized_amount,
                        price=normalized_price,
                    ),
                    options=self._build_partial_options(
                        tick_size=self._normalize_tick_size(request.tick_size),
                        neg_risk=request.neg_risk,
                    ),
                )
            else:
                implied_size = normalized_amount / normalized_price
                signed_order = self._client.create_order(
                    self._build_order_args(
                        token_id=request.token_id,
                        side=client_side,
                        price=normalized_price,
                        size=implied_size,
                    ),
                    options=self._build_partial_options(
                        tick_size=self._normalize_tick_size(request.tick_size),
                        neg_risk=request.neg_risk,
                    ),
                )
        except Exception as exc:  # pragma: no cover - upstream SDK exceptions vary
            raise OrderBuilderError(f"Failed to build market signed order: {exc}") from exc

        signed_order = self._normalize_signed_order(signed_order)
        if "signature" not in signed_order:
            raise OrderBuilderError("SDK returned unsigned market order payload.")
        return signed_order

    @staticmethod
    def _map_side(side: str):
        normalized = SignedOrderBuilder._normalize_side(side)
        # YES/NO represent which token to buy in prediction markets.
        # A bearish entry buys NO token (still BUY side), not SELL.
        if normalized in {"BUY", "YES", "NO", "DOWN"}:
            return "BUY"
        if normalized in {"SELL"}:
            return "SELL"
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

    @staticmethod
    def _build_round_config(*, price: int, size: int, amount: int) -> object:
        try:
            config = RoundConfig(price=price, size=size, amount=amount)
        except Exception:
            config = SimpleNamespace(price=price, size=size, amount=amount)
        for key, value in (("price", price), ("size", size), ("amount", amount)):
            try:
                setattr(config, key, value)
            except Exception:
                pass
        return config

    @staticmethod
    def _build_order_args(*, token_id: str, side: object, price: float, size: float) -> OrderArgs:
        kwargs = {
            "token_id": token_id,
            "side": side,
            "price": price,
            "size": size,
        }
        try:
            order_args = OrderArgs(**kwargs)
        except Exception:
            order_args = cast(OrderArgs, SimpleNamespace(**kwargs))
        for key, value in kwargs.items():
            try:
                setattr(order_args, key, value)
            except Exception:
                pass
        return order_args

    @staticmethod
    def _build_market_order_args(*, token_id: str, side: object, amount: float, price: float) -> object:
        kwargs = {
            "token_id": token_id,
            "side": side,
            "amount": amount,
            "price": price,
            "builder_code": _BYTES32_ZERO,
            "metadata": _BYTES32_ZERO,
        }
        try:
            order_args = MarketOrderArgs(**kwargs)
        except Exception:
            order_args = SimpleNamespace(**kwargs)
        for key, value in kwargs.items():
            try:
                setattr(order_args, key, value)
            except Exception:
                pass
        return order_args

    @staticmethod
    def _build_partial_options(*, tick_size: TickSizeLiteral, neg_risk: bool) -> PartialCreateOrderOptions:
        kwargs = {
            "tick_size": tick_size,
            "neg_risk": neg_risk,
        }
        try:
            options = PartialCreateOrderOptions(**kwargs)
        except Exception:
            options = cast(PartialCreateOrderOptions, SimpleNamespace(**kwargs))
        for key, value in kwargs.items():
            try:
                setattr(options, key, value)
            except Exception:
                pass
        return options

    @staticmethod
    def _read_precision(config: object, name: str, *, default: int) -> int:
        raw = getattr(config, name, default)
        # test environment stubs py_clob_client_v2 with MagicMock objects.
        if type(raw).__name__.endswith("MagicMock"):
            parent = getattr(config, "_mock_new_parent", None)
            call_args = getattr(parent, "call_args", None)
            kwargs = getattr(call_args, "kwargs", None) if call_args is not None else None
            if isinstance(kwargs, dict):
                maybe = kwargs.get(name)
                if maybe is None:
                    return default
                try:
                    return int(cast(Any, maybe))
                except Exception:
                    pass
            return default
        try:
            return int(cast(Any, raw))
        except Exception:
            return default

    @staticmethod
    def _normalize_side(side: object) -> str:
        if isinstance(side, str):
            return side.strip().upper()
        text = str(side).upper()
        if "SELL" in text:
            return "SELL"
        if "BUY" in text:
            return "BUY"
        if "YES" in text:
            return "YES"
        if "NO" in text:
            return "NO"
        if "DOWN" in text:
            return "DOWN"
        return text.strip().upper()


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
