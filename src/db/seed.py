from __future__ import annotations

from decimal import Decimal
from typing import Any, Protocol, TypedDict, TypeAlias, cast

from botocore.exceptions import ClientError  # type: ignore[import-untyped]

from src.db.engine import ensure_tables_exist, get_dynamodb_client, get_table
from src.db.models import RiskProfileConfig


class _DynamoTableProtocol(Protocol):
    def put_item(self, **kwargs: Any) -> Any: ...


_DynamoPrimitive: TypeAlias = str | int | Decimal
_DynamoItem: TypeAlias = dict[str, _DynamoPrimitive]


class _ClientErrorBody(TypedDict, total=False):
    Code: str


class _ClientErrorResponse(TypedDict, total=False):
    Error: _ClientErrorBody


PROFILES = [
    RiskProfileConfig(
        name="light",
        max_loss_day_pct=2.0,
        max_stake_trade_pct=1.0,
        max_open_positions=3,
        kelly_fraction=0.25,
        kelly_cap_pct=2.0,
        martingale_strategy="CLASSIC",
        martingale_max_steps=3,
        martingale_max_exposure_pct=5.0,
    ),
    RiskProfileConfig(
        name="balanced",
        max_loss_day_pct=5.0,
        max_stake_trade_pct=3.0,
        max_open_positions=7,
        kelly_fraction=0.5,
        kelly_cap_pct=5.0,
        martingale_strategy="CLASSIC",
        martingale_max_steps=5,
        martingale_max_exposure_pct=10.0,
    ),
    RiskProfileConfig(
        name="aggressive",
        max_loss_day_pct=10.0,
        max_stake_trade_pct=30.0,
        max_open_positions=15,
        kelly_fraction=0.75,
        kelly_cap_pct=10.0,
        martingale_strategy="CLASSIC",
        martingale_max_steps=8,
        martingale_max_exposure_pct=20.0,
    ),
]


def seed_risk_profiles(
    *,
    table: _DynamoTableProtocol | None = None,
    prefix: str | None = None,
    force: bool = False,
) -> None:
    risk_table: _DynamoTableProtocol = table or cast(
        _DynamoTableProtocol,
        get_table("risk_profile_configs", prefix=prefix),
    )

    for profile in PROFILES:
        item: _DynamoItem = {
            "pk": "RISK_PROFILE",
            "sk": profile.name,
            "name": profile.name,
            "max_loss_day_pct": Decimal(str(profile.max_loss_day_pct)),
            "max_stake_trade_pct": Decimal(str(profile.max_stake_trade_pct)),
            "max_open_positions": profile.max_open_positions,
            "kelly_fraction": Decimal(str(profile.kelly_fraction)),
            "kelly_cap_pct": Decimal(str(profile.kelly_cap_pct)),
            "martingale_max_steps": profile.martingale_max_steps,
            "martingale_max_exposure_pct": Decimal(str(profile.martingale_max_exposure_pct)),
            "martingale_strategy": profile.martingale_strategy or "CLASSIC",
        }
        if force:
            risk_table.put_item(Item=item)
        else:
            try:
                risk_table.put_item(
                    Item=item,
                    ConditionExpression="attribute_not_exists(pk) AND attribute_not_exists(sk)",
                )
            except ClientError as exc:
                response = cast(_ClientErrorResponse, getattr(exc, "response", {}))
                error_code = response.get("Error", {}).get("Code", "")
                if error_code != "ConditionalCheckFailedException":
                    raise


def bootstrap_database(prefix: str | None = None) -> list[str]:
    client = get_dynamodb_client()
    created_tables = ensure_tables_exist(client=client, prefix=prefix)
    seed_risk_profiles(prefix=prefix)
    return created_tables
