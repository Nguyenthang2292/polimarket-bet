from __future__ import annotations

from collections import deque
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import datetime, timezone
from logging import LogRecord
from typing import Any

LOG_FILTERS: tuple[str, ...] = ("all", "signals", "thresholds", "execution", "errors")

_SIGNAL_EVENTS = {
    "raw_signal",
    "raw_signal_skip",
    "gemini_filter_result",
}
_THRESHOLD_EVENTS = {
    "threshold_check",
    "vote_check",
    "weight_check",
    "avg_conf_check",
    "consensus_check",
    "consensus_opened",
    "consensus_closed",
}
_EXECUTION_EVENTS = {
    "execution_attempt",
    "execution_dry_run",
    "execution_success",
    "execution_failed",
    "execution_circuit_open",
}


@dataclass(slots=True)
class DebugFilterState:
    active_filter: str = "all"
    focused_agent: str | None = None
    log_frozen: bool = False
    compact_mode: bool = False
    refresh_paused: bool = False
    panel_focus_index: int = 0

    def cycle_filter(self) -> str:
        try:
            idx = LOG_FILTERS.index(self.active_filter)
        except ValueError:
            idx = 0
        self.active_filter = LOG_FILTERS[(idx + 1) % len(LOG_FILTERS)]
        return self.active_filter

    def toggle_freeze(self) -> bool:
        self.log_frozen = not self.log_frozen
        return self.log_frozen

    def set_focus_agent(self, agent_name: str | None) -> str | None:
        self.focused_agent = str(agent_name).strip().lower() or None
        return self.focused_agent

    def toggle_compact(self) -> bool:
        self.compact_mode = not self.compact_mode
        return self.compact_mode

    def toggle_refresh_pause(self) -> bool:
        self.refresh_paused = not self.refresh_paused
        return self.refresh_paused

    def cycle_panel_focus(self, panel_count: int) -> int:
        safe_count = max(int(panel_count), 1)
        self.panel_focus_index = (self.panel_focus_index + 1) % safe_count
        return self.panel_focus_index


@dataclass(slots=True)
class DebugEventRecorder:
    max_signals: int = 500
    max_thresholds: int = 500
    max_scans: int = 500
    max_decisions: int = 500
    max_execution: int = 200
    max_errors: int = 200
    max_logs: int = 400
    _recent_scan_candidates: deque[dict[str, Any]] = field(init=False)
    _recent_threshold_checks: deque[dict[str, Any]] = field(init=False)
    _recent_signals: deque[dict[str, Any]] = field(init=False)
    _recent_decisions: deque[dict[str, Any]] = field(init=False)
    _recent_execution_attempts: deque[dict[str, Any]] = field(init=False)
    _recent_errors: deque[dict[str, Any]] = field(init=False)
    _recent_logs: deque[dict[str, Any]] = field(init=False)

    def __post_init__(self) -> None:
        self._recent_scan_candidates = deque(maxlen=max(int(self.max_scans), 1))
        self._recent_threshold_checks = deque(maxlen=max(int(self.max_thresholds), 1))
        self._recent_signals = deque(maxlen=max(int(self.max_signals), 1))
        self._recent_decisions = deque(maxlen=max(int(self.max_decisions), 1))
        self._recent_execution_attempts = deque(maxlen=max(int(self.max_execution), 1))
        self._recent_errors = deque(maxlen=max(int(self.max_errors), 1))
        self._recent_logs = deque(maxlen=max(int(self.max_logs), 1))

    @staticmethod
    def _now_iso() -> str:
        return datetime.now(timezone.utc).isoformat()

    @staticmethod
    def _normalize(payload: dict[str, Any] | None) -> dict[str, Any]:
        base = dict(payload or {})
        base.setdefault("timestamp", DebugEventRecorder._now_iso())
        return base

    def record_scan_candidate(self, payload: dict[str, Any]) -> None:
        self._recent_scan_candidates.append(self._normalize(payload))

    def record_threshold(self, payload: dict[str, Any]) -> None:
        self._recent_threshold_checks.append(self._normalize(payload))

    def record_signal(self, payload: dict[str, Any]) -> None:
        self._recent_signals.append(self._normalize(payload))

    def record_decision(self, payload: dict[str, Any]) -> None:
        self._recent_decisions.append(self._normalize(payload))

    def record_execution(self, payload: dict[str, Any]) -> None:
        self._recent_execution_attempts.append(self._normalize(payload))

    def record_error(self, payload: dict[str, Any]) -> None:
        self._recent_errors.append(self._normalize(payload))

    def record_log(
        self,
        record: LogRecord,
        *,
        rendered_line: str,
        category: str,
    ) -> None:
        payload = {
            "timestamp": self._now_iso(),
            "level": str(record.levelname),
            "logger": str(record.name),
            "message": str(record.getMessage()),
            "rendered_line": str(rendered_line),
            "category": str(category or "all"),
        }
        self._recent_logs.append(payload)
        if str(record.levelname).upper() in {"ERROR", "CRITICAL"}:
            self.record_error(payload)

    @staticmethod
    def categorize_message(message: str, level: str) -> str:
        text = str(message or "")
        level_text = str(level or "").upper()
        first_token = text.split(" ", 1)[0].strip().lower() if text else ""
        if level_text in {"ERROR", "CRITICAL"}:
            return "errors"
        if first_token in _SIGNAL_EVENTS:
            return "signals"
        if first_token in _THRESHOLD_EVENTS:
            return "thresholds"
        if first_token in _EXECUTION_EVENTS:
            return "execution"
        return "all"

    def snapshot(
        self,
        *,
        log_filter: str = "all",
        focused_agent: str | None = None,
    ) -> dict[str, list[dict[str, Any]]]:
        normalized_filter = str(log_filter or "all").strip().lower()
        target_agent = str(focused_agent or "").strip().lower()

        logs: Iterable[dict[str, Any]] = self._recent_logs
        if normalized_filter in {"signals", "thresholds", "execution", "errors"}:
            logs = (row for row in logs if str(row.get("category")) == normalized_filter)
        if target_agent:
            logs = (row for row in logs if target_agent in str(row.get("logger", "")).lower())

        return {
            "scan_candidates": list(self._recent_scan_candidates),
            "threshold_checks": list(self._recent_threshold_checks),
            "signals": list(self._recent_signals),
            "decisions": list(self._recent_decisions),
            "execution_attempts": list(self._recent_execution_attempts),
            "errors": list(self._recent_errors),
            "logs": list(logs),
        }
