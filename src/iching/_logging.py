"""Logging helpers for the I Ching module (replaces modules.common.ui.logging)."""
import logging

_log = logging.getLogger("src.iching")


def log_info(msg: str) -> None:
    _log.info(msg)


def log_success(msg: str) -> None:
    _log.info(msg)


def log_warn(msg: str) -> None:
    _log.warning(msg)


def log_error(msg: str) -> None:
    _log.error(msg)
