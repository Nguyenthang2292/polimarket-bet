from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from rich.columns import Columns
from rich.console import Console
from rich.console import Group
from rich.live import Live
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

from .debug_recorder import DebugEventRecorder, DebugFilterState

_OUTCOME_STYLES: dict[str, str] = {
    "PASS": "bold bright_green",
    "BLOCK": "bold bright_red",
    "SKIP": "bold yellow",
    "RECOVERED": "bold bright_green",
    "DEGRADED": "bold yellow",
    "FAILED": "bold bright_red",
    "EXECUTED": "bold bright_green",
    "DRY_RUN": "bold cyan",
}
_LEVEL_STYLES: dict[str, str] = {
    "DEBUG": "dim bright_black",
    "INFO": "bright_cyan",
    "WARNING": "bold yellow",
    "WARN": "bold yellow",
    "ERROR": "bold bright_red",
    "CRITICAL": "bold white on red",
}
_LOGGER_STYLES: dict[str, str] = {
    "multi_agent.news_reader": "cyan",
    "multi_agent.arbitrage": "yellow",
    "multi_agent.sniper": "green",
    "multi_agent.whale_hunter": "magenta",
    "multi_agent.copycat": "blue",
    "multi_agent.reader": "white",
    "multi_agent.orchestrator": "bright_white",
    "multi_agent.ensemble_voter": "bold bright_white",
    "multi_agent.execution_gateway": "white",
}
_KEYWORD_RE = re.compile(r"\b(PASS|BLOCK|SKIP|RECOVERED|DEGRADED|FAILED|EXECUTED|DRY_RUN)\b")
_PROVIDER_AGENT_NAMES: dict[str, str] = {
    "news_market_provider": "news_reader",
    "arbitrage_signal_provider": "arbitrage",
    "sniper_signal_provider": "sniper",
    "whale_data_provider": "whale_hunter",
    "copycat_signal_provider": "copycat",
}
_SUMMARY_LOG_EVENTS: set[str] = {
    "local_debug_logs_only_starting",
    "local_debug_logs_only_stopped",
    "local_debug_starting",
    "local_debug_orchestrator_starting",
    "local_debug_orchestrator_started",
    "starting",
    "orchestrator",
    "orchestrator_stopped",
    "market_scan_start",
    "market_scan_done",
    "overlap_refresh_start",
    "overlap_refresh_done",
    "overlap_provider_candidate_fetch_done",
    "overlap_provider_candidate_fetch_timeout",
    "overlap_provider_candidate_fetch_failed",
    "overlap_refresh_partial_failure_keep_last_snapshot",
    "overlap_focus_size",
    "raw_signal",
    "raw_signal_skip",
    "gemini_filter_result",
    "threshold_check",
    "vote_check",
    "weight_check",
    "avg_conf_check",
    "consensus_check",
    "consensus_opened",
    "consensus_closed",
    "execution_attempt",
    "execution_dry_run",
    "execution_success",
    "execution_failed",
    "execution_circuit_open",
    "force_evaluate_start",
    "force_evaluate_done",
    "agent_paused",
    "agent_resumed",
    "capital_reset",
    "capital_reset_all",
}
_NORMAL_SUPPRESSED_EVENTS: set[str] = {
    "market_candidate_skip",
}
_SUMMARY_SUPPRESSED_EVENTS: set[str] = {
    "market_candidate",
    "market_candidate_skip",
}


@dataclass(slots=True)
class ColorLogBridge:
    logger_styles: dict[str, str] | None = None
    outcome_styles: dict[str, str] | None = None
    _logger_styles: dict[str, str] = field(init=False, repr=False)
    _outcome_styles: dict[str, str] = field(init=False, repr=False)

    def __post_init__(self) -> None:
        self._logger_styles = dict(_LOGGER_STYLES)
        if self.logger_styles:
            self._logger_styles.update(self.logger_styles)
        self._outcome_styles = dict(_OUTCOME_STYLES)
        if self.outcome_styles:
            self._outcome_styles.update(self.outcome_styles)

    @staticmethod
    def _fmt_time(created_epoch: float) -> str:
        return datetime.fromtimestamp(created_epoch, timezone.utc).strftime("%H:%M:%S")

    @staticmethod
    def _fmt_level(level: str) -> str:
        return str(level).upper().ljust(5)

    @staticmethod
    def _agent_name(logger_name: str) -> str:
        text = str(logger_name or "")
        if text.startswith("multi_agent."):
            return text.split(".", 1)[1]
        for provider_name, agent_name in _PROVIDER_AGENT_NAMES.items():
            if provider_name in text:
                return agent_name
        if "overlap_coordinator" in text:
            return "overlap"
        if "ensemble_voter" in text:
            return "ensemble"
        if "execution_gateway" in text:
            return "execution"
        if "debug_runtime" in text or "local_debug" in text:
            return "debug"
        if text.startswith("src.multi_agent."):
            return text.rsplit(".", 1)[-1]
        return text or "app"

    def _logger_style(self, logger_name: str) -> str:
        target = str(logger_name or "")
        if target in self._logger_styles:
            return self._logger_styles[target]
        for key, style in self._logger_styles.items():
            if target.startswith(key):
                return style
        agent_style_key = f"multi_agent.{self._agent_name(target)}"
        if agent_style_key in self._logger_styles:
            return self._logger_styles[agent_style_key]
        return "white"

    def format_record(self, record: logging.LogRecord) -> str:
        ts = self._fmt_time(float(getattr(record, "created", 0.0) or 0.0))
        level = self._fmt_level(getattr(record, "levelname", "INFO"))
        agent = self._agent_name(getattr(record, "name", ""))
        msg = str(record.getMessage())
        return f"{ts} | {level} | {agent:<18} | {msg}"

    def apply(self, line: str, record: logging.LogRecord) -> Text:
        text = Text(str(line))
        logger_style = self._logger_style(getattr(record, "name", ""))
        # timestamp + delimiters + level + agent area
        text.stylize("dim", 0, min(len(text), 8))
        text.stylize("bold", 11, min(len(text), 16))
        agent_start = line.find("|", 18)
        if agent_start >= 0:
            next_bar = line.find("|", agent_start + 1)
            if next_bar > agent_start:
                text.stylize(logger_style, agent_start + 2, next_bar - 1)

        for match in _KEYWORD_RE.finditer(line):
            token = match.group(1).upper()
            style = self._outcome_styles.get(token)
            if style:
                text.stylize(style, match.start(1), match.end(1))
        return text


class RichLiveLogHandler(logging.Handler):
    def __init__(
        self,
        live: Live,
        recorder: DebugEventRecorder,
        filter_state: DebugFilterState,
        bridge: ColorLogBridge | None = None,
    ) -> None:
        super().__init__()
        self._live = live
        self._recorder = recorder
        self._filter_state = filter_state
        self._bridge = bridge or ColorLogBridge()

    @staticmethod
    def _parse_event_payload(message: str) -> tuple[str, dict[str, Any]]:
        text = str(message or "").strip()
        if not text:
            return "", {}
        parts = text.split()
        event_name = parts[0].strip().lower()
        payload: dict[str, Any] = {}
        for token in parts[1:]:
            if "=" not in token:
                continue
            key, raw_value = token.split("=", 1)
            value = raw_value.strip().strip(",")
            payload[str(key).strip()] = value
        return event_name, payload

    def _is_visible(self, record: logging.LogRecord, category: str) -> bool:
        active_filter = str(self._filter_state.active_filter or "all").strip().lower()
        if active_filter in {"signals", "thresholds", "execution", "errors"}:
            if category != active_filter:
                return False
        focused = str(self._filter_state.focused_agent or "").strip().lower()
        if focused and focused not in str(record.name).lower():
            return False
        return True

    def emit(self, record: logging.LogRecord) -> None:
        try:
            line = self.format(record) if self.formatter else self._bridge.format_record(record)
            message = str(record.getMessage())
            category = self._recorder.categorize_message(
                message,
                str(record.levelname),
            )
            self._recorder.record_log(record, rendered_line=line, category=category)
            event_name, payload = self._parse_event_payload(message)
            if event_name == "market_candidate":
                payload.setdefault("agent", self._bridge._agent_name(record.name))
                payload.setdefault("market_id", payload.get("market"))
                self._recorder.record_scan_candidate(payload)
            elif event_name in {"threshold_check", "vote_check", "weight_check", "avg_conf_check", "consensus_check"}:
                payload.setdefault("event", event_name)
                payload.setdefault("market_id", payload.get("market"))
                payload.setdefault("check", event_name)
                self._recorder.record_threshold(payload)
            elif event_name in {"consensus_opened", "consensus_closed"}:
                payload.setdefault("event", event_name)
                payload.setdefault("market_id", payload.get("market"))
                self._recorder.record_decision(payload)
                self._recorder.record_threshold(payload)
            elif event_name in {"execution_attempt", "execution_dry_run", "execution_success", "execution_failed", "execution_circuit_open"}:
                payload.setdefault("event", event_name)
                payload.setdefault("market_id", payload.get("market"))
                self._recorder.record_execution(payload)
            elif event_name in {"raw_signal", "gemini_filter_result"}:
                payload.setdefault("event", event_name)
                payload.setdefault("agent_name", payload.get("agent", self._bridge._agent_name(record.name)))
                payload.setdefault("market_id", payload.get("market"))
                self._recorder.record_signal(payload)
            if self._filter_state.log_frozen:
                return
            if not self._is_visible(record, category):
                return
            # Do not print directly to the Live console. Out-of-band writes fight
            # rich.live screen management, cause scroll jumps in the alternate
            # screen, and make the dashboard feel frozen. The periodic refresh
            # renders recorded logs inside the Live Logs panel instead.
        except Exception:
            self.handleError(record)


class CliLogHandler(logging.Handler):
    def __init__(
        self,
        *,
        console: Console | None = None,
        bridge: ColorLogBridge | None = None,
        include_non_app: bool = False,
        detail: str = "summary",
    ) -> None:
        super().__init__()
        self._console = console or Console()
        self._bridge = bridge or ColorLogBridge()
        self._include_non_app = bool(include_non_app)
        normalized_detail = str(detail or "summary").strip().lower()
        self._detail = normalized_detail if normalized_detail in {"summary", "normal", "verbose"} else "summary"

    @staticmethod
    def _is_app_logger(logger_name: str) -> bool:
        target = str(logger_name or "").strip().lower()
        return target.startswith(
            (
                "multi_agent",
                "src.multi_agent",
                "src.execution",
                "src.ingestion",
                "src.wallet_copy",
                "__main__",
            )
        )

    @staticmethod
    def _event_name(message: str) -> str:
        return str(message or "").strip().split(" ", 1)[0].strip().lower()

    def _should_emit(self, record: logging.LogRecord) -> bool:
        if not self._include_non_app and not self._is_app_logger(record.name):
            return False
        if int(record.levelno) >= logging.WARNING:
            return True
        if self._detail == "verbose":
            return True

        event_name = self._event_name(record.getMessage())
        if self._detail == "normal":
            return event_name not in _NORMAL_SUPPRESSED_EVENTS

        if event_name in _SUMMARY_SUPPRESSED_EVENTS:
            return False
        if event_name in _SUMMARY_LOG_EVENTS:
            return True
        return int(record.levelno) >= logging.INFO and record.name.startswith("multi_agent.")

    def emit(self, record: logging.LogRecord) -> None:
        try:
            if not self._should_emit(record):
                return
            line = self.format(record) if self.formatter else self._bridge.format_record(record)
            self._console.print(self._bridge.apply(line, record))
        except Exception:
            self.handleError(record)


class DashboardRenderer:
    def render(
        self,
        *,
        config_path: str,
        uptime_seconds: float,
        log_level: str,
        execution_enabled: bool,
        status: dict[str, Any],
        snapshot: dict[str, list[dict[str, Any]]],
        filter_state: DebugFilterState,
        key_map: list[tuple[int, str]],
        last_action: str | None,
    ) -> Group:
        mode = "LIVE" if execution_enabled else "DRY_RUN"
        header = self._render_header(
            config_path=config_path,
            uptime_seconds=uptime_seconds,
            mode=mode,
            execution_enabled=execution_enabled,
            log_level=log_level,
            active_consensus=len(status.get("active_consensuses", []) or []),
            last_action=last_action,
        )
        top = Columns(
            [
                self._render_agents_table(status),
                self._render_focus_panel(snapshot),
                self._render_ensemble_panel(status),
            ],
            equal=True,
            expand=True,
        )
        signals = self._render_signals_panel(snapshot, compact=filter_state.compact_mode)
        thresholds = self._render_thresholds_panel(snapshot, compact=filter_state.compact_mode)
        logs = self._render_logs_panel(snapshot, compact=filter_state.compact_mode)
        footer = self._render_footer(
            key_map=key_map,
            active_filter=filter_state.active_filter,
            focused_agent=filter_state.focused_agent,
            compact=filter_state.compact_mode,
            refresh_paused=filter_state.refresh_paused,
            frozen=filter_state.log_frozen,
        )
        return Group(header, top, signals, thresholds, logs, footer)

    def _render_header(
        self,
        *,
        config_path: str,
        uptime_seconds: float,
        mode: str,
        execution_enabled: bool,
        log_level: str,
        active_consensus: int,
        last_action: str | None,
    ) -> Panel:
        uptime = max(int(uptime_seconds), 0)
        hh = uptime // 3600
        mm = (uptime % 3600) // 60
        ss = uptime % 60
        title = (
            f"Multi-Agent Local Debug | mode={mode} | execution_enabled={execution_enabled} | "
            f"log={str(log_level).upper()}"
        )
        body = Text()
        body.append(f"config={config_path} | uptime={hh:02d}:{mm:02d}:{ss:02d} | ")
        body.append(f"active_consensus={active_consensus}")
        if last_action:
            body.append("\n")
            body.append(f"last_action={last_action}", style="bold yellow")
        return Panel(body, title=title, border_style="cyan")

    def _render_agents_table(self, status: dict[str, Any]) -> Panel:
        table = Table(expand=True)
        table.add_column("Agent", style="bold")
        table.add_column("Status")
        table.add_column("Budget")
        table.add_column("Deployed")
        table.add_column("Use%")
        agents = status.get("agents", {})
        capital = status.get("capital", {})
        for name in sorted(set(agents.keys()) | set(capital.keys())):
            agent_state = str((agents.get(name) or {}).get("status", "UNKNOWN"))
            if agent_state == "HEALTHY":
                style = "green"
            elif agent_state == "DEGRADED":
                style = "yellow"
            elif agent_state == "FAILED":
                style = "red"
            else:
                style = "white"
            cap = capital.get(name, {})
            table.add_row(
                name,
                f"[{style}]{agent_state}[/{style}]",
                f"{float(cap.get('budget_limit', 0.0)):.1f}",
                f"{float(cap.get('deployed', 0.0)):.1f}",
                f"{float(cap.get('utilization_pct', 0.0)):.1f}",
            )
        return Panel(table, title="Agents")

    def _render_focus_panel(self, snapshot: dict[str, list[dict[str, Any]]]) -> Panel:
        table = Table(expand=True)
        table.add_column("Market")
        table.add_column("Agent")
        table.add_column("Score")
        rows = snapshot.get("scan_candidates", [])[-8:]
        for row in rows:
            table.add_row(
                str(row.get("market_id", "")),
                str(row.get("agent", "")),
                str(row.get("score", "")),
            )
        if not rows:
            table.add_row("-", "-", "-")
        return Panel(table, title="Focus / Scan")

    def _render_ensemble_panel(self, status: dict[str, Any]) -> Panel:
        recent = status.get("recent_consensus", []) or []
        table = Table(expand=True)
        table.add_column("Market")
        table.add_column("Dir")
        table.add_column("Conf")
        for row in recent[-6:]:
            table.add_row(
                str(row.get("market_id", "")),
                str(row.get("direction", "")),
                f"{float(row.get('avg_confidence', 0.0)):.2f}",
            )
        if not recent:
            table.add_row("-", "-", "-")
        return Panel(table, title="Ensemble")

    def _render_signals_panel(
        self,
        snapshot: dict[str, list[dict[str, Any]]],
        *,
        compact: bool,
    ) -> Panel:
        rows = snapshot.get("signals", [])
        limit = 6 if compact else 10
        table = Table(expand=True)
        table.add_column("Time", width=8)
        table.add_column("Agent")
        table.add_column("Market")
        table.add_column("Dir")
        table.add_column("Conf")
        table.add_column("Size")
        for row in rows[-limit:]:
            ts = str(row.get("timestamp", ""))[:19].replace("T", " ")
            table.add_row(
                ts[-8:] if ts else "",
                str(row.get("agent_name", row.get("agent", ""))),
                str(row.get("market_id", "")),
                str(row.get("direction", "")),
                f"{float(row.get('confidence', 0.0)):.2f}",
                f"{float(row.get('size', 0.0)):.2f}",
            )
        if not rows:
            table.add_row("-", "-", "-", "-", "-", "-")
        return Panel(table, title="Recent Signals")

    def _render_thresholds_panel(
        self,
        snapshot: dict[str, list[dict[str, Any]]],
        *,
        compact: bool,
    ) -> Panel:
        rows = snapshot.get("threshold_checks", [])
        limit = 5 if compact else 8
        table = Table(expand=True)
        table.add_column("Market")
        table.add_column("Type")
        table.add_column("Result")
        table.add_column("Detail")
        for row in rows[-limit:]:
            market = str(row.get("market_id", row.get("market", "")))
            check_type = str(row.get("check", row.get("event", "")))
            result = str(row.get("result", ""))
            detail = str(row.get("detail", ""))
            style = _OUTCOME_STYLES.get(result.upper(), "white")
            table.add_row(market, check_type, f"[{style}]{result}[/{style}]", detail)
        if not rows:
            table.add_row("-", "-", "-", "-")
        return Panel(table, title="Thresholds / Decisions")

    def _render_logs_panel(
        self,
        snapshot: dict[str, list[dict[str, Any]]],
        *,
        compact: bool,
    ) -> Panel:
        logs = snapshot.get("logs", [])
        limit = 8 if compact else 16
        body = Text()
        for idx, row in enumerate(logs[-limit:]):
            if idx:
                body.append("\n")
            body.append_text(self._render_log_row(row))
        if not logs:
            body.append("(no logs)", style="dim")
        return Panel(body, title="Live Logs")

    def _render_log_row(self, row: dict[str, Any]) -> Text:
        line = str(row.get("rendered_line", ""))
        level = str(row.get("level", "")).upper()
        logger_name = str(row.get("logger", ""))
        level_style = _LEVEL_STYLES.get(level, "white")
        logger_style = ColorLogBridge()._logger_style(logger_name)

        text = Text(line)
        text.stylize(level_style)
        level_token = f"| {level}"
        level_pos = line.find(level_token)
        if level_pos >= 0:
            text.stylize(level_style, level_pos + 2, min(len(line), level_pos + 2 + len(level)))

        first_bar = line.find("|")
        second_bar = line.find("|", first_bar + 1) if first_bar >= 0 else -1
        third_bar = line.find("|", second_bar + 1) if second_bar >= 0 else -1
        if second_bar >= 0 and third_bar > second_bar:
            text.stylize(logger_style, second_bar + 2, third_bar - 1)

        if line[:8].count(":") == 2:
            text.stylize("dim", 0, 8)

        for match in _KEYWORD_RE.finditer(line):
            style = _OUTCOME_STYLES.get(match.group(1).upper())
            if style:
                text.stylize(style, match.start(1), match.end(1))
        return text

    def _render_footer(
        self,
        *,
        key_map: list[tuple[int, str]],
        active_filter: str,
        focused_agent: str | None,
        compact: bool,
        refresh_paused: bool,
        frozen: bool,
    ) -> Panel:
        mapping = " ".join(f"{idx}={name}" for idx, name in key_map) if key_map else "1-6=none"
        body = (
            "[q]quit [p]pause-refresh [l]compact [f]filter [tab]focus [r]reset "
            "1-6=eval Shift+1-6=pause/resume\n"
            f"filter={active_filter} focus={focused_agent or '-'} compact={compact} "
            f"refresh_paused={refresh_paused} log_frozen={frozen} | {mapping}"
        )
        return Panel(body, border_style="blue")
