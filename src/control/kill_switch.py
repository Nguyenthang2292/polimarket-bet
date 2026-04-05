from __future__ import annotations

import time
from typing import Callable, Protocol, TypedDict, cast

import boto3  # type: ignore[import-untyped]
import structlog
from botocore.config import Config  # type: ignore[import-untyped]

from src.config import settings


logger = structlog.get_logger()

KILL_SWITCH_KEY = f"{settings.aws_secrets_manager_prefix}/kill-switch"


class _SSMParameter(TypedDict):
    Value: str


class _GetParameterResponse(TypedDict):
    Parameter: _SSMParameter


class _SSMClientProtocol(Protocol):
    def get_parameter(self, *, Name: str) -> _GetParameterResponse: ...


_boto3_client = cast(Callable[..., _SSMClientProtocol], getattr(boto3, "client"))


class KillSwitch:
    """Reads kill switch state from SSM Parameter Store or env."""

    def __init__(
        self,
        enabled: bool = False,
        cache_ttl_seconds: float = 5.0,
    ) -> None:
        self._forced = enabled
        self._cache_ttl_seconds = max(0.0, cache_ttl_seconds)
        self._cached_value = False
        self._last_checked_at = 0.0
        self._ssm: _SSMClientProtocol = _boto3_client(
            "ssm",
            region_name=settings.aws_region,
            config=Config(
                connect_timeout=1,
                read_timeout=1,
                retries={"max_attempts": 1, "mode": "standard"},
            ),
        )

    def is_active(self) -> bool:
        if self._forced:
            return True

        now = time.monotonic()
        if (now - self._last_checked_at) < self._cache_ttl_seconds:
            return self._cached_value

        try:
            resp = self._ssm.get_parameter(Name=KILL_SWITCH_KEY)
            value = resp["Parameter"]["Value"].strip().lower()
            self._cached_value = value == "true"
            self._last_checked_at = now
            return self._cached_value
        except Exception:
            # Keep previous value on transient AWS/network failures.
            self._last_checked_at = now
            return self._cached_value

    def activate(self) -> None:
        self._forced = True
        self._cached_value = True
        self._last_checked_at = time.monotonic()
        logger.critical("kill_switch.activated")
