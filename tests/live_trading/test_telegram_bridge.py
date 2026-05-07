from __future__ import annotations

import logging
from dataclasses import dataclass

from src.live_trading.telegram_bridge import TelegramBridge


class _DummyNotifier:
    def __init__(self) -> None:
        self.enabled = True
        self.calls: list[tuple[str, str]] = []

    def send_async(self, text: str, *, level: str = "info") -> bool:
        self.calls.append((text, level))
        return True


def test_safe_on_signal_sends_trade_notification() -> None:
    notifier = _DummyNotifier()
    bridge = TelegramBridge(notifier=notifier, summary_interval_sec=900.0)

    bridge.safe_on_signal(
        {
            "phase": "EXECUTED",
            "success": True,
            "market_id": "mkt-1",
            "side": "YES",
            "stake_usdc": 12.5,
            "confidence_score": 0.78,
            "agreement_ratio": 0.64,
            "degraded": True,
            "missing_sources": ["grok"],
            "penalty_applied": 0.08,
            "order_id": "ord-1",
            "order_status": "LIVE",
            "summary": "order is LIVE on book",
        }
    )

    assert notifier.calls
    text, level = notifier.calls[-1]
    assert level == "trade"
    assert "[LIVE-BOT] EXECUTED" in text
    assert "Market: mkt-1" in text
    assert "Degraded: yes missing=grok penalty=0.08" in text


def test_safe_on_signal_sends_skip_reason_notification() -> None:
    notifier = _DummyNotifier()
    bridge = TelegramBridge(notifier=notifier, summary_interval_sec=900.0)

    bridge.safe_on_signal(
        {
            "phase": "SKIP",
            "success": False,
            "market_id": "mkt-skip",
            "confidence_score": 0.6295,
            "agreement_ratio": 0.8702,
            "summary": "abs(edge_score)=0.015 < 0.050 gate",
        }
    )

    assert notifier.calls
    text, level = notifier.calls[-1]
    assert level == "info"
    assert "[LIVE-BOT] SKIP" in text
    assert "Market: mkt-skip" in text
    assert "Reason: abs(edge_score)=0.015 < 0.050 gate" in text
    assert "Confidence: 0.63" in text
    assert "Agreement: 0.87" in text


def test_safe_on_tp_close_sends_trade_notification_and_accumulates_session_pnl() -> None:
    notifier = _DummyNotifier()
    bridge = TelegramBridge(notifier=notifier, summary_interval_sec=900.0)
    payload = {
        "success": True,
        "market": "Will Trump win 2024?",
        "outcome": "YES",
        "fill_price": 0.72,
        "fill_size": 12.5,
        "cost_usdc": 4.8,
        "tier_index": 0,
        "total_tiers": 3,
        "partial_close_pct": 30.0,
        "remaining_qty": 29.1667,
        "next_tier_at_pct": 30.0,
    }

    bridge.safe_on_tp_close(payload)
    bridge.safe_on_tp_close(payload)

    assert len(notifier.calls) == 2
    text, level = notifier.calls[-1]
    assert level == "trade"
    assert "[PARTIAL TP] Will Trump win 2024?" in text
    assert "Tier: 1/3 | Outcome: YES" in text
    assert "Closed: (30%) 12.5000 shares @ $0.7200" in text
    assert "Realized: +$4.20" in text
    assert "Remaining: ~29.1667 shares" in text
    assert "Next tier: +30% profit" in text
    assert "Session P&L today: +$8.40" in text


def test_safe_on_tp_close_ignores_failures() -> None:
    notifier = _DummyNotifier()
    bridge = TelegramBridge(notifier=notifier, summary_interval_sec=900.0)

    bridge.safe_on_tp_close({"success": False, "error": "close failed"})

    assert notifier.calls == []


def test_session_pnl_resets_when_utc_day_changes(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    notifier = _DummyNotifier()
    bridge = TelegramBridge(notifier=notifier, summary_interval_sec=900.0)

    @dataclass
    class _Day:
        tm_year: int
        tm_yday: int

    day = _Day(tm_year=2025, tm_yday=100)
    monkeypatch.setattr("src.live_trading.telegram_bridge.time.gmtime", lambda: day)

    assert bridge._add_tp_pnl(5.0) == 5.0
    day.tm_yday = 101

    assert bridge._get_session_pnl() == 0.0


def test_safe_on_signal_dedupes_repeated_skip_reason() -> None:
    notifier = _DummyNotifier()
    bridge = TelegramBridge(notifier=notifier, summary_interval_sec=900.0)
    payload = {
        "phase": "SKIP",
        "success": False,
        "market_id": "mkt-skip",
        "summary": "decision gate",
    }

    bridge.safe_on_signal(payload)
    bridge.safe_on_signal(payload)

    skip_alerts = [text for text, level in notifier.calls if level == "info" and "[LIVE-BOT] SKIP" in text]
    assert len(skip_alerts) == 1


def test_handle_log_record_dedupes_and_ignores_known_events() -> None:
    notifier = _DummyNotifier()
    bridge = TelegramBridge(notifier=notifier, summary_interval_sec=900.0)

    record = logging.LogRecord(
        name="src.live_trading.runtime",
        level=logging.ERROR,
        pathname=__file__,
        lineno=1,
        msg={"event": "live.fetch_failed", "market_id": "mkt-2", "error": "boom"},
        args=(),
        exc_info=None,
    )
    bridge.handle_log_record(record)
    bridge.handle_log_record(record)

    alerts = [call for call in notifier.calls if call[1] in {"warning", "error"}]
    assert len(alerts) == 1
    assert "live.fetch_failed" in alerts[0][0]

    ignored = logging.LogRecord(
        name="src.live_trading.runtime",
        level=logging.WARNING,
        pathname=__file__,
        lineno=1,
        msg={"event": "live.execution_failed", "market_id": "mkt-2", "error": "ignored"},
        args=(),
        exc_info=None,
    )
    bridge.handle_log_record(ignored)
    alerts_after = [call for call in notifier.calls if call[1] in {"warning", "error"}]
    assert len(alerts_after) == 1



def test_handle_log_record_ignores_non_actionable_warning() -> None:
    notifier = _DummyNotifier()
    bridge = TelegramBridge(notifier=notifier, summary_interval_sec=900.0)

    record = logging.LogRecord(
        name="src.enrichment.data_gatherer",
        level=logging.WARNING,
        pathname=__file__,
        lineno=1,
        msg={
            "event": "enrichment.pytrends_unavailable",
            "market_id": "mkt-3",
            "error": "Missing optional dependency 'pandas'",
        },
        args=(),
        exc_info=None,
    )

    bridge.handle_log_record(record)

    assert notifier.calls == []


def test_handle_log_record_forwards_grok_operator_errors() -> None:
    notifier = _DummyNotifier()
    bridge = TelegramBridge(notifier=notifier, summary_interval_sec=900.0, provider_circuit_alert_ttl_sec=900.0)

    record = logging.LogRecord(
        name="src.enrichment.data_gatherer",
        level=logging.ERROR,
        pathname=__file__,
        lineno=1,
        msg={
            "event": "provider_circuit.opened",
            "provider": "grok",
            "kind": "operator",
            "reason": "quota",
            "retry_after_sec": 3599.0,
            "error": "insufficient credits",
        },
        args=(),
        exc_info=None,
    )

    bridge.handle_log_record(record)

    assert len(notifier.calls) == 1
    text, level = notifier.calls[0]
    assert level == "error"
    assert "Provider circuit opened" in text
    assert "Provider: GROK" in text
    assert "Reason: quota" in text


def test_handle_log_record_ignores_generic_grok_failures() -> None:
    notifier = _DummyNotifier()
    bridge = TelegramBridge(notifier=notifier, summary_interval_sec=900.0)

    dual_record = logging.LogRecord(
        name="src.enrichment.dual_signal_extractor",
        level=logging.WARNING,
        pathname=__file__,
        lineno=1,
        msg={
            "event": "dual_extractor.grok_failed",
            "market_id": "mkt-4",
            "error": "temporary upstream issue",
        },
        args=(),
        exc_info=None,
    )
    gatherer_record = logging.LogRecord(
        name="src.enrichment.data_gatherer",
        level=logging.WARNING,
        pathname=__file__,
        lineno=1,
        msg={
            "event": "enrichment.grok_fallback_failed",
            "market_id": "mkt-4",
            "error": "temporary upstream issue",
        },
        args=(),
        exc_info=None,
    )

    bridge.handle_log_record(dual_record)
    bridge.handle_log_record(gatherer_record)

    assert notifier.calls == []


def test_handle_log_record_forwards_web_client_failures() -> None:
    notifier = _DummyNotifier()
    bridge = TelegramBridge(notifier=notifier, summary_interval_sec=900.0)

    record = logging.LogRecord(
        name="src.enrichment.grok_web_client",
        level=logging.ERROR,
        pathname=__file__,
        lineno=1,
        msg={
            "event": "grok_web_client.web_failed_no_fallback",
            "market_id": "mkt-web",
            "error": "Timed out waiting for Grok response",
        },
        args=(),
        exc_info=None,
    )

    bridge.handle_log_record(record)

    assert len(notifier.calls) == 1
    text, level = notifier.calls[0]
    assert level == "error"
    assert "grok_web_client.web_failed_no_fallback" in text
    assert "Market: mkt-web" in text
    assert "Timed out waiting for Grok response" in text


def test_handle_log_record_forwards_web_session_auth_failures() -> None:
    notifier = _DummyNotifier()
    bridge = TelegramBridge(notifier=notifier, summary_interval_sec=900.0)

    record = logging.LogRecord(
        name="src.enrichment.web_session_manager",
        level=logging.ERROR,
        pathname=__file__,
        lineno=1,
        msg={
            "event": "web_session_manager.auth_failed",
            "provider": "gemini",
            "error": "sign_in_prompt_detected",
        },
        args=(),
        exc_info=None,
    )

    bridge.handle_log_record(record)

    assert len(notifier.calls) == 1
    text, level = notifier.calls[0]
    assert level == "error"
    assert "web_session_manager.auth_failed" in text
    assert "sign_in_prompt_detected" in text


def test_handle_log_record_forwards_enrichment_timeouts() -> None:
    notifier = _DummyNotifier()
    bridge = TelegramBridge(notifier=notifier, summary_interval_sec=900.0)

    record = logging.LogRecord(
        name="src.enrichment.data_gatherer",
        level=logging.WARNING,
        pathname=__file__,
        lineno=1,
        msg={
            "event": "enrichment.gemini_search_timeout",
            "market_id": "mkt-timeout",
            "error": "timed out",
            "timeout_sec": 0.01,
        },
        args=(),
        exc_info=None,
    )

    bridge.handle_log_record(record)

    assert len(notifier.calls) == 1
    text, level = notifier.calls[0]
    assert level == "warning"
    assert "enrichment.gemini_search_timeout" in text
    assert "Market: mkt-timeout" in text
    assert "timed out" in text


def test_handle_log_record_forwards_web_client_action_required() -> None:
    notifier = _DummyNotifier()
    bridge = TelegramBridge(notifier=notifier, summary_interval_sec=900.0)

    record = logging.LogRecord(
        name="src.enrichment.data_gatherer",
        level=logging.ERROR,
        pathname=__file__,
        lineno=1,
        msg={
            "event": "enrichment.web_client_action_required",
            "provider": "gemini",
            "market_id": "mkt-action",
            "error": "Gemini web client failed. Action: refresh login through noVNC and redeploy.",
        },
        args=(),
        exc_info=None,
    )

    bridge.handle_log_record(record)

    assert len(notifier.calls) == 1
    text, level = notifier.calls[0]
    assert level == "error"
    assert "enrichment.web_client_action_required" in text
    assert "Market: mkt-action" in text
    assert "noVNC" in text


def test_provider_circuit_alert_dedupes_without_market_id() -> None:
    notifier = _DummyNotifier()
    bridge = TelegramBridge(notifier=notifier, summary_interval_sec=900.0, provider_circuit_alert_ttl_sec=900.0)

    record_market_a = logging.LogRecord(
        name="src.enrichment.data_gatherer",
        level=logging.ERROR,
        pathname=__file__,
        lineno=1,
        msg={
            "event": "provider_circuit.opened",
            "provider": "grok",
            "kind": "operator",
            "reason": "quota",
            "market_id": "mkt-1",
            "retry_after_sec": 3500.0,
        },
        args=(),
        exc_info=None,
    )
    record_market_b = logging.LogRecord(
        name="src.enrichment.data_gatherer",
        level=logging.ERROR,
        pathname=__file__,
        lineno=1,
        msg={
            "event": "provider_circuit.opened",
            "provider": "grok",
            "kind": "operator",
            "reason": "quota",
            "market_id": "mkt-2",
            "retry_after_sec": 3490.0,
        },
        args=(),
        exc_info=None,
    )

    bridge.handle_log_record(record_market_a)
    bridge.handle_log_record(record_market_b)

    assert len(notifier.calls) == 1

def test_summary_counters_reset_after_send() -> None:
    notifier = _DummyNotifier()
    bridge = TelegramBridge(notifier=notifier, summary_interval_sec=900.0)

    bridge.safe_on_status({"scan_state": "SCANNING", "grok_status": "LOCKED", "gemini_status": "IDLE"})
    bridge.safe_on_signal(
        {
            "phase": "ERROR",
            "market_id": "mkt-err",
            "error_message": "bad request",
            "summary": "bad request",
            "success": False,
        }
    )
    bridge._send_summary()
    bridge._send_summary()

    summaries = [text for text, level in notifier.calls if level == "info" and "[LIVE-BOT] Summary" in text]
    assert len(summaries) == 2
    assert "Cycles started: 1" in summaries[0]
    assert "Bus errors: 1" in summaries[0]
    assert "Lock events: 1" in summaries[0]

    assert "Cycles started: 0" in summaries[1]
    assert "Bus errors: 0" in summaries[1]
    assert "Lock events: 0" in summaries[1]


def test_timeout_error_does_not_contain_refresh_login_wording() -> None:
    notifier = _DummyNotifier()
    bridge = TelegramBridge(notifier=notifier, summary_interval_sec=900.0)

    record = logging.LogRecord(
        name="src.enrichment.data_gatherer",
        level=logging.WARNING,
        pathname=__file__,
        lineno=1,
        msg={
            "event": "enrichment.grok_timeout",
            "market_id": "mkt-to-1",
            "error": "timed out after 150.0s",
            "timeout_sec": 150.0,
        },
        args=(),
        exc_info=None,
    )

    bridge.handle_log_record(record)

    alerts = [text for text, _ in notifier.calls]
    assert len(alerts) >= 1
    combined = " ".join(alerts)
    assert "refresh" not in combined.lower() and "novnc" not in combined.lower()


def test_auth_error_contains_refresh_login_wording() -> None:
    notifier = _DummyNotifier()
    bridge = TelegramBridge(notifier=notifier, summary_interval_sec=900.0)

    record = logging.LogRecord(
        name="src.enrichment.data_gatherer",
        level=logging.ERROR,
        pathname=__file__,
        lineno=1,
        msg={
            "event": "enrichment.grok_auth_error",
            "market_id": "mkt-auth",
            "error": "Grok web client failed: unauthorized. Action: refresh Grok login on the Europe EC2 via noVNC.",
        },
        args=(),
        exc_info=None,
    )

    bridge.handle_log_record(record)

    alerts = [text for text, _ in notifier.calls]
    assert len(alerts) >= 1
    assert any("refresh" in text.lower() or "novnc" in text.lower() for text in alerts)


def test_web_client_action_required_timeout_error_does_not_say_refresh_login() -> None:
    from src.enrichment.data_gatherer import _web_client_action_error

    timeout_msg = _web_client_action_error(
        provider="Grok",
        detail="timed out after 150.0s",
        timeout=True,
    )
    assert "refresh" not in timeout_msg.lower()
    assert "novnc" not in timeout_msg.lower()
    assert "retry" in timeout_msg.lower()
    assert "diagnostics" in timeout_msg.lower()
    assert "timeout" in timeout_msg.lower() or "timed out" in timeout_msg.lower()


def test_web_client_action_required_auth_error_contains_refresh_login() -> None:
    from src.enrichment.data_gatherer import _web_client_action_error

    auth_msg = _web_client_action_error(
        provider="Grok",
        detail="unauthorized",
        timeout=False,
    )
    assert "refresh" in auth_msg.lower()
    assert "novnc" in auth_msg.lower()
    assert "Action: refresh Grok login" in auth_msg


def test_web_client_action_required_grok_auth_error_contains_operator_action() -> None:
    from src.enrichment.data_gatherer import _web_client_action_error

    captcha_msg = _web_client_action_error(
        provider="Grok",
        detail="CAPTCHA detected",
        timeout=False,
    )
    assert "Action:" in captcha_msg
    assert "refresh" in captcha_msg.lower()
    assert "novnc" in captcha_msg.lower()

