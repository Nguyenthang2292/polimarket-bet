from __future__ import annotations

import asyncio
import logging
import threading
import time
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from src.gui.event_bus import AppEventBus
from src.notifications import TelegramNotifier

_TRADE_PHASES: set[str] = {"EXECUTED", "FILLED", "ACCEPTED"}
_LOG_EVENT_IGNORE: set[str] = {
    "live.enrichment_failed",
    "live.execution_failed",
    "telegram_send_failed",
}
_LOG_EVENT_ALLOW: set[str] = {
    "live.runtime_cycle_failed",
    "live.fetch_failed",
    "live.dynamo_reader_failed",
    "headless.dynamo_reader_unavailable",
    "headless.open_orders_fetcher_unavailable",
    "live.iching_filter_failed",
    "enrichment.gemini_search_timeout",
    "enrichment.grok_auth_error",
    "enrichment.grok_timeout",
    "enrichment.web_client_action_required",
    "provider_circuit.opened",
    "gemini_web_client.fallback_preflight_failed",
    "gemini_web_client.search_control_unavailable",
    "gemini_web_client.web_failed_falling_back",
    "gemini_web_client.web_failed_no_fallback",
    "grok_web_client.fallback_preflight_failed",
    "grok_web_client.startup_captcha_switch_to_virtual_display",
    "grok_web_client.web_failed_falling_back",
    "grok_web_client.web_failed_no_fallback",
    "web_session_manager.auth_failed",
    "web_session_manager.captcha_detected",
    "web_session_manager.cleanup_delete_control_missing",
    "web_session_manager.cleanup_failed",
    "web_session_manager.cleanup_no_conversation_selector",
    "web_session_manager.cleanup_selector_failed",
    "web_session_manager.rate_limit_detected",
}
_LOG_LOGGER_PREFIX_IGNORE: tuple[str, ...] = (
    "src.notifications.telegram",
    "src.live_trading.telegram_bridge",
)


@dataclass(slots=True)
class _SummarySnapshot:
    cycles_started: int
    trades_executed: int
    total_stake_usdc: float
    bus_errors: int
    runtime_log_errors: int
    lock_events: int


class TelegramLogHandler(logging.Handler):
    """Root logger handler forwarding runtime warning/error logs to TelegramBridge."""

    def __init__(self, bridge: TelegramBridge) -> None:
        super().__init__(level=logging.WARNING)
        self._bridge = bridge

    def emit(self, record: logging.LogRecord) -> None:
        try:
            self._bridge.handle_log_record(record)
        except Exception:
            # Never fail logging pipeline because of Telegram forwarding.
            return


class TelegramBridge:
    """Forward live trading events and runtime logs to Telegram."""

    def __init__(
        self,
        notifier: TelegramNotifier,
        *,
        summary_interval_sec: float = 900.0,
        dynamo_reader: Any | None = None,
        provider_circuit_alert_ttl_sec: float = 900.0,
    ) -> None:
        self._notifier = notifier
        self._summary_interval_sec = max(float(summary_interval_sec), 1.0)
        self._dynamo_reader = dynamo_reader

        self._lock = threading.Lock()
        self._log_handler: TelegramLogHandler | None = None
        self._attached = False
        self._shutdown_expected = False

        self._started_at = time.monotonic()
        self._cycles_started = 0
        self._trades_executed = 0
        self._total_stake_usdc = 0.0
        self._bus_errors = 0
        self._runtime_log_errors = 0
        self._lock_events = 0

        self._dedupe_ttl_sec = 60.0
        self._dedupe_seen: dict[str, float] = {}
        self._dedupe_ttls: dict[str, float] = {}
        self._provider_circuit_alert_ttl_sec = max(float(provider_circuit_alert_ttl_sec), 1.0)

        self._session_pnl_usdc: float = 0.0
        self._session_pnl_reset_day: tuple[int, int] = (-1, -1)

    def attach(self, bus: AppEventBus) -> None:
        if self._attached:
            return
        bus.subscribe("LIVE_SIGNAL_EVENT", self.safe_on_signal)
        bus.subscribe("LIVE_STATUS", self.safe_on_status)
        bus.subscribe("TP_POSITION_CLOSE_RESULT", self.safe_on_tp_close)
        self._attached = True

    def install_log_handler(self) -> None:
        if self._log_handler is not None:
            return
        handler = TelegramLogHandler(self)
        logging.getLogger().addHandler(handler)
        self._log_handler = handler

    def uninstall_log_handler(self) -> None:
        handler = self._log_handler
        if handler is None:
            return
        logging.getLogger().removeHandler(handler)
        self._log_handler = None

    def mark_shutdown_expected(self) -> None:
        self._shutdown_expected = True

    async def run_summary_loop(self, stop_event: asyncio.Event) -> None:
        while not stop_event.is_set():
            try:
                await asyncio.wait_for(stop_event.wait(), timeout=self._summary_interval_sec)
            except TimeoutError:
                self._send_summary()
                continue
            break

    def safe_on_signal(self, payload: dict[str, Any] | None) -> None:
        try:
            self._on_signal(payload)
        except Exception:
            logging.getLogger(__name__).exception("headless.telegram_bridge_signal_handler_failed")

    def safe_on_status(self, payload: dict[str, Any] | None) -> None:
        try:
            self._on_status(payload)
        except Exception:
            logging.getLogger(__name__).exception("headless.telegram_bridge_status_handler_failed")

    def handle_log_record(self, record: logging.LogRecord) -> None:
        level = str(record.levelname or "").lower()
        if level not in {"warning", "error", "critical"}:
            return

        logger_name = str(record.name or "")
        if any(logger_name.startswith(prefix) for prefix in _LOG_LOGGER_PREFIX_IGNORE):
            return

        event, market_id, error_text, payload = self._extract_log_fields(record)
        if event in _LOG_EVENT_IGNORE:
            return
        if record.levelno < logging.CRITICAL and event not in _LOG_EVENT_ALLOW:
            return

        if event == "provider_circuit.opened":
            provider = str(payload.get("provider") or "").strip().lower()
            kind = str(payload.get("kind") or "operator").strip().lower()
            reason = str(payload.get("reason") or "operator_error").strip().lower()
            if not provider:
                provider = "unknown"
            dedupe_key = f"provider_circuit|{provider}|{kind}|{reason}"
            if not self._should_emit_dedup(dedupe_key, ttl_sec=self._provider_circuit_alert_ttl_sec):
                return
            retry_after = self._as_float(payload.get("retry_after_sec"))
            text = self._format_provider_circuit_opened(
                provider=provider,
                reason=reason,
                retry_after_sec=retry_after,
            )
            self._notifier.send_async(text, level="error")
            return

        dedupe_key = f"log|{level}|{logger_name}|{event}|{market_id}|{error_text}"
        if not self._should_emit_dedup(dedupe_key):
            return

        with self._lock:
            self._runtime_log_errors += 1

        text = self._format_runtime_error(
            event=event or "(message)",
            market_id=market_id,
            error_text=error_text,
        )
        self._notifier.send_async(text, level="error" if level in {"error", "critical"} else "warning")

    def safe_on_tp_close(self, payload: dict | None) -> None:
        try:
            self._on_tp_close(payload)
        except Exception:
            logging.getLogger(__name__).exception("headless.telegram_bridge_tp_close_handler_failed")

    def _on_tp_close(self, payload: dict | None) -> None:
        if not isinstance(payload, Mapping):
            return
        if not bool(payload.get("success")):
            return

        fill_price = self._as_float(payload.get("fill_price"))
        fill_size = self._as_float(payload.get("fill_size"))
        if fill_size <= 0:
            return
        cost_usdc = self._as_float(payload.get("cost_usdc"))
        realized = fill_price * fill_size - cost_usdc
        session_pnl = self._add_tp_pnl(realized)

        text = self._format_tp_close(payload, realized_pnl=realized, session_pnl=session_pnl)
        self._notifier.send_async(text, level="trade")

    def _get_session_pnl(self) -> float:
        t = time.gmtime()
        today = (t.tm_year, t.tm_yday)
        with self._lock:
            if today != self._session_pnl_reset_day:
                self._session_pnl_usdc = 0.0
                self._session_pnl_reset_day = today
            return self._session_pnl_usdc

    def _add_tp_pnl(self, realized_pnl: float) -> float:
        t = time.gmtime()
        today = (t.tm_year, t.tm_yday)
        with self._lock:
            if today != self._session_pnl_reset_day:
                self._session_pnl_usdc = 0.0
                self._session_pnl_reset_day = today
            self._session_pnl_usdc += realized_pnl
            return self._session_pnl_usdc

    def _format_tp_close(
        self,
        payload: Mapping[str, Any],
        *,
        realized_pnl: float,
        session_pnl: float,
    ) -> str:
        market = str(payload.get("market") or "-")
        outcome = str(payload.get("outcome") or "-")
        fill_price = self._as_float(payload.get("fill_price"))
        fill_size = self._as_float(payload.get("fill_size"))
        tier_index = payload.get("tier_index")
        total_tiers = payload.get("total_tiers")
        partial_close_pct = payload.get("partial_close_pct")
        remaining_qty = self._as_float(payload.get("remaining_qty"))
        next_tier_at_pct = payload.get("next_tier_at_pct")

        tier_label = (
            f"{int(tier_index) + 1}/{int(total_tiers)}"
            if tier_index is not None and total_tiers
            else "?"
        )

        closed_pct_text = ""
        if partial_close_pct is not None:
            closed_pct_text = f" ({partial_close_pct:.0f}%)"

        lines = [
            f"💰 [PARTIAL TP] {market}",
            f"Tier: {tier_label} | Outcome: {outcome}",
            f"Closed:{closed_pct_text} {fill_size:.4f} shares @ ${fill_price:.4f}",
            f"Realized: {self._format_signed_usdc(realized_pnl)}",
        ]

        if remaining_qty > 0:
            lines.append(f"Remaining: ~{remaining_qty:.4f} shares")

        if isinstance(next_tier_at_pct, str) and next_tier_at_pct == "trailing":
            lines.append("Next tier: trailing stop")
        elif isinstance(next_tier_at_pct, (int, float)):
            lines.append(f"Next tier: +{next_tier_at_pct:.0f}% profit")

        lines.append(f"📊 Session P&L today: {self._format_signed_usdc(session_pnl)}")
        return "\n".join(lines)

    def _on_signal(self, payload: dict[str, Any] | None) -> None:
        if not isinstance(payload, Mapping):
            return

        phase = str(payload.get("phase") or "").upper()
        success = bool(payload.get("success"))
        if phase in _TRADE_PHASES and success:
            stake = self._as_float(payload.get("stake_usdc"))
            with self._lock:
                self._trades_executed += 1
                self._total_stake_usdc += max(stake, 0.0)
            self._notifier.send_async(self._format_trade(payload), level="trade")
            return

        if phase == "ERROR":
            with self._lock:
                self._bus_errors += 1
            self._notifier.send_async(self._format_bus_error(payload), level="error")
            return

        if phase == "SKIP":
            market_id = str(payload.get("market_id") or "-")
            reason = self._resolve_skip_reason(payload)
            dedupe_key = f"signal_skip|{market_id}|{reason}"
            if self._should_emit_dedup(dedupe_key, ttl_sec=60.0):
                self._notifier.send_async(self._format_skip(payload), level="info")

    def _on_status(self, payload: dict[str, Any] | None) -> None:
        if not isinstance(payload, Mapping):
            return

        scan_state = str(payload.get("scan_state") or "").upper()
        grok_status = str(payload.get("grok_status") or "").upper()
        gemini_status = str(payload.get("gemini_status") or "").upper()
        engine_state = str(payload.get("engine_state") or "").upper()

        with self._lock:
            if scan_state == "SCANNING":
                self._cycles_started += 1
            if grok_status == "LOCKED" or gemini_status == "LOCKED":
                self._lock_events += 1

        if engine_state == "ERROR":
            self._notifier.send_async(self._format_status_alert(payload), level="error")
        elif engine_state == "STOPPED" and not self._shutdown_expected:
            self._notifier.send_async(self._format_status_alert(payload), level="warning")

    def _send_summary(self) -> None:
        balance_usdc, open_positions = self._fetch_balance_and_positions()
        snapshot = self._consume_summary_snapshot()
        uptime = self._format_uptime()
        text = self._format_summary(
            snapshot=snapshot,
            balance_usdc=balance_usdc,
            open_positions=open_positions,
            uptime=uptime,
        )
        self._notifier.send_async(text, level="info")

    def _fetch_balance_and_positions(self) -> tuple[float | None, int | None]:
        reader = self._dynamo_reader
        if reader is None:
            return None, None

        balance_usdc: float | None = None
        open_positions_count: int | None = None

        try:
            balance_info = reader.get_account_balance_allowance()
            if isinstance(balance_info, Mapping):
                balance_raw = balance_info.get("account_balance")
                if balance_raw is not None:
                    balance_usdc = self._as_float(balance_raw)
        except Exception:
            logging.getLogger(__name__).warning("headless.telegram_bridge_balance_fetch_failed")

        try:
            positions = reader.get_open_positions()
            open_positions_count = len(positions or [])
        except Exception:
            logging.getLogger(__name__).warning("headless.telegram_bridge_positions_fetch_failed")

        return balance_usdc, open_positions_count

    def _consume_summary_snapshot(self) -> _SummarySnapshot:
        with self._lock:
            snapshot = _SummarySnapshot(
                cycles_started=self._cycles_started,
                trades_executed=self._trades_executed,
                total_stake_usdc=self._total_stake_usdc,
                bus_errors=self._bus_errors,
                runtime_log_errors=self._runtime_log_errors,
                lock_events=self._lock_events,
            )
            self._cycles_started = 0
            self._trades_executed = 0
            self._total_stake_usdc = 0.0
            self._bus_errors = 0
            self._runtime_log_errors = 0
            self._lock_events = 0
            return snapshot

    def _extract_log_fields(self, record: logging.LogRecord) -> tuple[str, str, str, Mapping[str, Any]]:
        # structlog records routed through stdlib store the event_dict in
        # record._record (set by ProcessorFormatter.wrap_for_formatter);
        # record.msg is set to "" in that path.
        _structlog_record = getattr(record, "_record", None)
        msg: Any = _structlog_record if isinstance(_structlog_record, Mapping) else record.msg

        event = ""
        market_id = ""
        error_text = ""
        payload: Mapping[str, Any] = {}

        if isinstance(msg, Mapping):
            payload = msg
            event = str(msg.get("event") or "").strip()
            market_id = str(msg.get("market_id") or "").strip()
            error_raw = msg.get("error") or msg.get("error_message")
            if error_raw is not None:
                error_text = str(error_raw).strip()

        if not event:
            event = str(getattr(record, "event", "") or "").strip()
        if not event:
            event = record.getMessage().strip()
        if not error_text and record.exc_info:
            error_text = str(record.exc_info[1]).strip() if record.exc_info[1] is not None else ""
        return event, market_id, error_text, payload

    def _should_emit_dedup(self, key: str, *, ttl_sec: float | None = None) -> bool:
        ttl = self._dedupe_ttl_sec if ttl_sec is None else max(float(ttl_sec), 0.0)
        now = time.monotonic()
        with self._lock:
            stale_keys = [
                k
                for k, ts in self._dedupe_seen.items()
                if now - ts >= self._dedupe_ttls.get(k, self._dedupe_ttl_sec)
            ]
            for stale in stale_keys:
                self._dedupe_seen.pop(stale, None)
                self._dedupe_ttls.pop(stale, None)

            last_seen = self._dedupe_seen.get(key)
            if last_seen is not None and (now - last_seen) < ttl:
                return False
            self._dedupe_seen[key] = now
            self._dedupe_ttls[key] = ttl
            return True

    @staticmethod
    def _format_provider_circuit_opened(*, provider: str, reason: str, retry_after_sec: float) -> str:
        retry_minutes = max(int(round(retry_after_sec / 60.0)), 0)
        return "\n".join(
            [
                "[LIVE-BOT] Provider circuit opened",
                f"Provider: {provider.upper()}",
                f"Reason: {reason}",
                f"Retry after: {retry_minutes}m",
                "Action: provider calls disabled temporarily; refresh login/config before resetting the circuit",
            ]
        )

    def _format_trade(self, payload: Mapping[str, Any]) -> str:
        phase = str(payload.get("phase") or "").upper()
        market_id = str(payload.get("market_id") or "-")
        side = str(payload.get("side") or "-").upper()
        stake = self._as_float(payload.get("stake_usdc"))
        confidence = payload.get("confidence_score")
        agreement = payload.get("agreement_ratio")
        degraded = bool(payload.get("degraded"))
        missing_sources = payload.get("missing_sources")
        penalty_applied = self._as_float(payload.get("penalty_applied"))
        order_id = str(payload.get("order_id") or "-")
        order_status = str(payload.get("order_status") or "-")
        summary = str(payload.get("summary") or "-")

        lines = [
            f"[LIVE-BOT] {phase}",
            f"Market: {market_id}",
            f"Side: {side}",
            f"Stake: ${stake:.2f}",
        ]
        if confidence is not None:
            lines.append(f"Confidence: {self._as_float(confidence):.2f}")
        if agreement is not None:
            lines.append(f"Agreement: {self._as_float(agreement):.2f}")
        if degraded:
            missing_text = self._format_missing_sources(missing_sources)
            lines.append(f"Degraded: yes{missing_text} penalty={penalty_applied:.2f}")
        lines.extend(
            [
                f"Order: {order_id}",
                f"Status: {order_status}",
                f"Summary: {summary}",
            ]
        )
        return "\n".join(lines)

    def _format_bus_error(self, payload: Mapping[str, Any]) -> str:
        market_id = str(payload.get("market_id") or "-")
        summary = str(payload.get("summary") or "").strip()
        error = str(payload.get("error_message") or summary or "unknown error").strip()
        return "\n".join(
            [
                "[LIVE-BOT] Runtime error",
                "Event: LIVE_SIGNAL_EVENT.ERROR",
                f"Market: {market_id}",
                f"Error: {error}",
            ]
        )

    def _format_skip(self, payload: Mapping[str, Any]) -> str:
        market_id = str(payload.get("market_id") or "-")
        confidence = payload.get("confidence_score")
        agreement = payload.get("agreement_ratio")
        degraded = bool(payload.get("degraded"))
        missing_sources = payload.get("missing_sources")
        penalty_applied = self._as_float(payload.get("penalty_applied"))
        reason = self._resolve_skip_reason(payload)

        lines = [
            "[LIVE-BOT] SKIP",
            f"Market: {market_id}",
            f"Reason: {reason}",
        ]
        if confidence is not None:
            lines.append(f"Confidence: {self._as_float(confidence):.2f}")
        if agreement is not None:
            lines.append(f"Agreement: {self._as_float(agreement):.2f}")
        if degraded:
            missing_text = self._format_missing_sources(missing_sources)
            lines.append(f"Degraded: yes{missing_text} penalty={penalty_applied:.2f}")
        return "\n".join(lines)

    def _format_status_alert(self, payload: Mapping[str, Any]) -> str:
        return "\n".join(
            [
                "[LIVE-BOT] Engine status alert",
                f"Engine: {str(payload.get('engine_state') or '-').upper()}",
                f"Scan: {str(payload.get('scan_state') or '-').upper()}",
                f"Grok: {str(payload.get('grok_status') or '-').upper()}",
                f"Gemini: {str(payload.get('gemini_status') or '-').upper()}",
            ]
        )

    def _format_runtime_error(
        self,
        *,
        event: str,
        market_id: str,
        error_text: str,
    ) -> str:
        lines = [
            "[LIVE-BOT] Runtime error",
            f"Event: {event}",
        ]
        if market_id:
            lines.append(f"Market: {market_id}")
        if error_text:
            lines.append(f"Error: {error_text}")
        return "\n".join(lines)

    def _format_summary(
        self,
        *,
        snapshot: _SummarySnapshot,
        balance_usdc: float | None,
        open_positions: int | None,
        uptime: str,
    ) -> str:
        timestamp = time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime())
        balance_text = f"${balance_usdc:,.2f} USDC" if balance_usdc is not None else "N/A"
        open_positions_text = str(open_positions) if open_positions is not None else "N/A"
        total_errors = snapshot.bus_errors + snapshot.runtime_log_errors
        return "\n".join(
            [
                f"[LIVE-BOT] Summary - {timestamp}",
                "",
                f"Cycles started: {snapshot.cycles_started}",
                f"Trades executed: {snapshot.trades_executed}",
                f"Total stake: ${snapshot.total_stake_usdc:.2f}",
                f"Bus errors: {snapshot.bus_errors}",
                f"Runtime log errors: {snapshot.runtime_log_errors}",
                f"Total errors: {total_errors}",
                f"Lock events: {snapshot.lock_events}",
                f"Balance: {balance_text}",
                f"Open positions: {open_positions_text}",
                f"Uptime: {uptime}",
            ]
        )

    def _format_uptime(self) -> str:
        elapsed = max(int(time.monotonic() - self._started_at), 0)
        hours, rem = divmod(elapsed, 3600)
        minutes, _ = divmod(rem, 60)
        return f"{hours}h {minutes}m"

    @staticmethod
    def _as_float(value: Any) -> float:
        try:
            return float(value)
        except (TypeError, ValueError):
            return 0.0

    @staticmethod
    def _format_signed_usdc(value: float) -> str:
        sign = "+" if value >= 0 else "-"
        return f"{sign}${abs(value):.2f}"

    @staticmethod
    def _format_missing_sources(value: Any) -> str:
        if isinstance(value, (list, tuple, set)):
            sources = [str(item).strip() for item in value if str(item).strip()]
            if sources:
                return f" missing={','.join(sources)}"
        return " "

    @staticmethod
    def _resolve_skip_reason(payload: Mapping[str, Any]) -> str:
        summary = str(payload.get("summary") or "").strip()
        if summary:
            return summary
        reasons = payload.get("reasons")
        if isinstance(reasons, (list, tuple)):
            joined = ", ".join(str(item).strip() for item in reasons if str(item).strip())
            if joined:
                return joined
        error = str(payload.get("error_message") or "").strip()
        return error or "signal skipped"

