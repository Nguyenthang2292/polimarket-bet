from __future__ import annotations

from typing import Any

from src.notifications import TelegramNotifier


class _FakeResponse:
    def __init__(self, *, status_code: int = 200, body: dict[str, Any] | None = None, text: str = "OK") -> None:
        self.status_code = status_code
        self._body = body or {"ok": True}
        self.text = text

    def json(self) -> dict[str, Any]:
        return dict(self._body)


class _FakeClient:
    def __init__(self, *args: Any, **kwargs: Any) -> None:
        _ = (args, kwargs)

    def __enter__(self) -> "_FakeClient":
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> bool:
        _ = (exc_type, exc, tb)
        return False

    def post(self, url: str, data: dict[str, Any]) -> _FakeResponse:
        _ = url
        self._calls.append(data)
        return _FakeResponse()


def test_level_to_prefix_mapping(monkeypatch) -> None:
    calls: list[dict[str, Any]] = []

    class _Client(_FakeClient):
        _calls = calls

    monkeypatch.setattr("src.notifications.telegram.httpx.Client", _Client)

    notifier = TelegramNotifier("token", "chat", max_retries=1)
    assert notifier.send("order opened", level="trade") is True
    notifier.close()

    assert calls
    assert str(calls[0]["text"]).startswith("💰 [TRADE] ")


def test_retry_with_backoff_on_transient_failures(monkeypatch) -> None:
    attempts = {"count": 0}
    sleeps: list[float] = []

    class _RetryClient(_FakeClient):
        _calls: list[dict[str, Any]] = []

        def post(self, url: str, data: dict[str, Any]) -> _FakeResponse:
            _ = (url, data)
            attempts["count"] += 1
            if attempts["count"] < 3:
                raise RuntimeError("temporary network")
            return _FakeResponse()

    monkeypatch.setattr("src.notifications.telegram.httpx.Client", _RetryClient)
    monkeypatch.setattr("src.notifications.telegram.time.sleep", lambda seconds: sleeps.append(float(seconds)))

    notifier = TelegramNotifier("token", "chat", max_retries=3, max_messages_per_minute=0)
    assert notifier.send("hello", level="info") is True
    notifier.close()

    assert attempts["count"] == 3
    assert sleeps[:2] == [1.0, 2.0]


def test_send_async_enqueues_and_worker_drains(monkeypatch) -> None:
    sent: list[tuple[str, str]] = []

    notifier = TelegramNotifier("token", "chat", max_retries=1)
    monkeypatch.setattr(notifier, "send", lambda text, *, level="info": sent.append((str(text), str(level))) or True)

    assert notifier.send_async("a", level="signal") is True
    assert notifier.send_async("b", level="error") is True
    notifier.flush(timeout_sec=2.0)
    notifier.close()

    assert ("a", "signal") in sent
    assert ("b", "error") in sent


def test_set_my_commands_posts_chat_scoped_payload(monkeypatch) -> None:
    calls: list[dict[str, Any]] = []
    urls: list[str] = []

    class _Client(_FakeClient):
        _calls = calls

        def post(self, url: str, data: dict[str, Any]) -> _FakeResponse:
            urls.append(url)
            return super().post(url, data)

    monkeypatch.setattr("src.notifications.telegram.httpx.Client", _Client)

    notifier = TelegramNotifier("token", "chat", max_retries=1)
    ok = notifier.set_my_commands(
        [
            {"command": "/help", "description": "Help"},
            {"command": "agents", "description": "Multi-agent commands"},
        ],
        scope_chat_id=1950162091,
    )
    notifier.close()

    assert ok is True
    assert urls and urls[0].endswith("/setMyCommands")
    assert calls
    assert '"command": "help"' in str(calls[0]["commands"])
    assert '"command": "agents"' in str(calls[0]["commands"])
    assert '"type": "chat"' in str(calls[0]["scope"])
    assert "1950162091" in str(calls[0]["scope"])


def test_throttle_blocks_burst(monkeypatch) -> None:
    calls: list[dict[str, Any]] = []
    sleeps: list[float] = []
    timeline = iter([0.0, 1.0, 61.0, 61.1])

    class _Client(_FakeClient):
        _calls = calls

    monkeypatch.setattr("src.notifications.telegram.httpx.Client", _Client)
    monkeypatch.setattr("src.notifications.telegram.time.sleep", lambda seconds: sleeps.append(float(seconds)))
    monkeypatch.setattr(
        "src.notifications.telegram.time.monotonic",
        lambda: next(timeline, 61.1),
    )

    notifier = TelegramNotifier("token", "chat", max_retries=1, max_messages_per_minute=1)
    assert notifier.send("msg-1", level="info") is True
    assert notifier.send("msg-2", level="info") is True
    notifier.close()

    assert len(calls) == 2
    assert any(delay >= 59.0 for delay in sleeps)


def test_missing_credentials_disables_notifier_safely() -> None:
    notifier = TelegramNotifier("", "")

    assert notifier.enabled is False
    assert notifier.send("hello", level="info") is False
    assert notifier.send_async("hello", level="info") is False

    notifier.close()


def test_format_periodic_summary_win_rate_ratio_is_rendered_as_percent() -> None:
    text = TelegramNotifier.format_periodic_summary(
        tracked_wallets=1,
        signals_1h=0,
        trades_1h=0,
        pnl_1h=0.0,
        open_positions=0,
        errors_1h=0,
        uptime="1h00m",
        top_wallets=[
            {
                "address": "0xa617000000000000000000000000000000005129",
                "score": 79.3,
                "win_rate": 0.793,
                "roi_30d": 4.6,
                "total_trades": 1502,
                "last_active_str": "16h ago",
            }
        ],
    )
    assert "win=79%  roi30d=+4.6%" in text


def test_format_periodic_summary_win_rate_percent_stays_percent() -> None:
    text = TelegramNotifier.format_periodic_summary(
        tracked_wallets=1,
        signals_1h=0,
        trades_1h=0,
        pnl_1h=0.0,
        open_positions=0,
        errors_1h=0,
        uptime="1h00m",
        top_wallets=[
            {
                "address": "0xa617000000000000000000000000000000005129",
                "score": 79.3,
                "win_rate": 79.3,
                "roi_30d": 4.6,
                "total_trades": 1502,
                "last_active_str": "16h ago",
            }
        ],
    )
    assert "win=79%  roi30d=+4.6%" in text


def test_format_periodic_summary_includes_multi_agent_lines() -> None:
    text = TelegramNotifier.format_periodic_summary(
        tracked_wallets=2,
        signals_1h=1,
        trades_1h=1,
        pnl_1h=3.5,
        open_positions=1,
        errors_1h=0,
        uptime="2h30m",
        multi_agent_lines=[
            "🤖 Multi-agent: total=6 healthy=6 degraded=0 failed=0 unknown=0",
            "   Active consensus: 1 | Ensemble cap: $10/$300",
        ],
    )
    assert "🤖 Multi-agent: total=6 healthy=6 degraded=0 failed=0 unknown=0" in text
    assert "Active consensus: 1 | Ensemble cap: $10/$300" in text
