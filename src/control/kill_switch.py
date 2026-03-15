from __future__ import annotations

import boto3  # type: ignore[import-untyped]
import structlog

from src.config import settings


logger = structlog.get_logger()

KILL_SWITCH_KEY = f"{settings.aws_secrets_manager_prefix}/kill-switch"


class KillSwitch:
    """Reads kill switch state from SSM Parameter Store or env."""

    def __init__(self, enabled: bool = False) -> None:
        self._forced = enabled

    def is_active(self) -> bool:
        if self._forced:
            return True

        try:
            ssm = boto3.client("ssm", region_name=settings.aws_region)
            resp = ssm.get_parameter(Name=KILL_SWITCH_KEY)
            value = resp["Parameter"]["Value"].strip().lower()
            return value == "true"
        except Exception:
            return False

    def activate(self) -> None:
        self._forced = True
        logger.critical("kill_switch.activated")
