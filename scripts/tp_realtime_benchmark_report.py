from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from src.config import settings
from src.execution.market_close_executor import PositionCloseResult
from src.execution.position_take_profit_service import PositionTakeProfitService
from src.execution.wallet_position_provider import WalletPosition
from src.gui.event_bus import AppEventBus


@dataclass
class ScenarioResult:
    token_count: int
    ack_p50: float | None
    ack_p95: float | None
    ack_p99: float | None
    fill_p50: float | None
    fill_p95: float | None
    fill_p99: float | None
    queue_age_p50: float | None
    queue_age_p95: float | None
    queue_age_p99: float | None
    stale_ratio: float
    starvation: bool


class _Provider:
    def __init__(self, positions: list[WalletPosition]) -> None:
        self._positions = positions
        self.last_sync_error: str | None = None

    def sync_positions(self) -> list[WalletPosition]:
        return list(self._positions)


class _Executor:
    def update_config(self, **_kwargs: object) -> None:
        return None

    async def close_position(self, position: WalletPosition, **kwargs: object) -> PositionCloseResult:
        now_iso = datetime.now(timezone.utc).isoformat()
        return PositionCloseResult(
            token_id=str(position.token_id),
            success=True,
            retry_count=1,
            status="MATCHED",
            fill_size=float(position.net_qty),
            t_submit_ack=now_iso,
            t_first_fill=now_iso,
            t_full_fill=now_iso,
            idempotency_key=str(kwargs.get("idempotency_key") or ""),
            stale_quote_used=bool(kwargs.get("stale_quote_used")),
        )


def _position(token_id: str, *, stale: bool) -> WalletPosition:
    return WalletPosition(
        token_id=token_id,
        market_id=f"m-{token_id}",
        condition_id=f"c-{token_id}",
        outcome="YES",
        question=f"Market {token_id}",
        net_qty=10.0,
        total_buy_qty=10.0,
        avg_entry_price=0.5,
        cost_usdc=5.0,
        mark_price=0.7,
        best_bid=0.7,
        best_ask=0.71,
        quote_age_seconds=35.0 if stale else 1.0,
        quote_is_stale=stale,
    )


def _percentiles(values: list[float]) -> tuple[float | None, float | None, float | None]:
    if not values:
        return (None, None, None)
    sorted_values = sorted(values)

    def percentile(p: float) -> float:
        if len(sorted_values) == 1:
            return float(sorted_values[0])
        idx = (len(sorted_values) - 1) * p
        lo = int(idx)
        hi = min(lo + 1, len(sorted_values) - 1)
        frac = idx - lo
        return float(sorted_values[lo] + (sorted_values[hi] - sorted_values[lo]) * frac)

    return (percentile(0.50), percentile(0.95), percentile(0.99))


def _run_scenario(token_count: int) -> ScenarioResult:
    bus = AppEventBus()
    metrics_events: list[dict[str, Any]] = []
    close_events: list[dict[str, Any]] = []

    bus.subscribe("TP_REALTIME_METRICS", lambda payload: metrics_events.append(payload))
    bus.subscribe("TP_POSITION_CLOSE_RESULT", lambda payload: close_events.append(payload))

    positions = [_position(f"token-{idx+1}", stale=(idx == 0 and token_count > 1)) for idx in range(token_count)]

    service = PositionTakeProfitService(
        wallet_provider=_Provider(positions),
        close_executor=_Executor(),
        event_bus=bus,
        enabled=True,
        target_pct=10.0,
        scan_interval_sec=1,
    )

    service._run_scan_cycle()  # noqa: SLF001
    bus.drain()

    if not metrics_events:
        raise RuntimeError(f"No TP_REALTIME_METRICS emitted for scenario {token_count} token(s)")

    latest = metrics_events[-1]
    windows = dict(latest.get("latency_windows") or {})
    w60 = dict(windows.get("w60s") or {})

    ack = dict(w60.get("detect_to_ack_ms") or {})
    fill = dict(w60.get("detect_to_first_fill_ms") or {})

    queue_age_samples = [float(event.get("pending_age_sec") or 0.0) for event in close_events]
    queue_age_p50, queue_age_p95, queue_age_p99 = _percentiles(queue_age_samples)

    closed_tokens = {str(event.get("token_id") or "") for event in close_events}
    starvation = len(closed_tokens) < token_count

    return ScenarioResult(
        token_count=token_count,
        ack_p50=float(ack["p50"]) if ack.get("p50") is not None else None,
        ack_p95=float(ack["p95"]) if ack.get("p95") is not None else None,
        ack_p99=float(ack["p99"]) if ack.get("p99") is not None else None,
        fill_p50=float(fill["p50"]) if fill.get("p50") is not None else None,
        fill_p95=float(fill["p95"]) if fill.get("p95") is not None else None,
        fill_p99=float(fill["p99"]) if fill.get("p99") is not None else None,
        queue_age_p50=queue_age_p50,
        queue_age_p95=queue_age_p95,
        queue_age_p99=queue_age_p99,
        stale_ratio=float(latest.get("stale_quote_trigger_ratio") or 0.0),
        starvation=starvation,
    )


def _fmt_ms(value: float | None) -> str:
    if value is None:
        return "N/A"
    return f"{value:.2f}"


def _fmt_ratio(value: float) -> str:
    return f"{value:.3f}"


def main() -> int:
    original_paper_mode = settings.paper_mode
    settings.paper_mode = False
    try:
        results = [_run_scenario(1), _run_scenario(3), _run_scenario(5)]
    finally:
        settings.paper_mode = original_paper_mode

    r5 = next(result for result in results if result.token_count == 5)
    gate_ack = (r5.ack_p95 or float("inf")) <= 1000.0
    gate_fill = (r5.fill_p95 or float("inf")) <= 3000.0
    gate_starvation = not r5.starvation
    go_no_go = gate_ack and gate_fill and gate_starvation

    lines: list[str] = []
    lines.append("# TP Realtime M5 Assurance Benchmark Report")
    lines.append("")
    lines.append(f"Generated at: {datetime.now(timezone.utc).isoformat()}")
    lines.append("")
    lines.append("## Scenarios")
    lines.append("")
    lines.append("- 1 token trigger continuous")
    lines.append("- 3 token trigger simultaneous")
    lines.append("- 5 token trigger simultaneous")
    lines.append("")
    lines.append("## KPI Summary")
    lines.append("")
    lines.append("| Scenario | Ack P50 (ms) | Ack P95 (ms) | Ack P99 (ms) | Fill P50 (ms) | Fill P95 (ms) | Fill P99 (ms) | QueueAge P50 (s) | QueueAge P95 (s) | QueueAge P99 (s) | Stale Ratio | Starvation |")
    lines.append("| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | :---: |")
    for result in results:
        lines.append(
            "| "
            f"{result.token_count} token"
            " | "
            f"{_fmt_ms(result.ack_p50)}"
            " | "
            f"{_fmt_ms(result.ack_p95)}"
            " | "
            f"{_fmt_ms(result.ack_p99)}"
            " | "
            f"{_fmt_ms(result.fill_p50)}"
            " | "
            f"{_fmt_ms(result.fill_p95)}"
            " | "
            f"{_fmt_ms(result.fill_p99)}"
            " | "
            f"{_fmt_ms(result.queue_age_p50)}"
            " | "
            f"{_fmt_ms(result.queue_age_p95)}"
            " | "
            f"{_fmt_ms(result.queue_age_p99)}"
            " | "
            f"{_fmt_ratio(result.stale_ratio)}"
            " | "
            f"{'NO' if result.starvation else 'YES'}"
            " |"
        )

    lines.append("")
    lines.append("## Release Gate (5-token)")
    lines.append("")
    lines.append(f"- P95 SLA B <= 1s (detect->ack): {'PASS' if gate_ack else 'FAIL'}")
    lines.append(f"- P95 SLA C <= 3s (detect->fill): {'PASS' if gate_fill else 'FAIL'}")
    lines.append(f"- No starvation in 5-token run: {'PASS' if gate_starvation else 'FAIL'}")
    lines.append("")
    lines.append(f"## Verdict: {'GO' if go_no_go else 'NO-GO'}")
    lines.append("")
    lines.append("## Notes")
    lines.append("")
    lines.append("- This benchmark is synthetic and deterministic in local test conditions.")
    lines.append("- Use production-shadow data for final release approval if required by ops policy.")
    lines.append("")

    report_path = Path("reports") / "2026-04-12-tp-realtime-benchmark-report.md"
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text("\n".join(lines), encoding="utf-8")
    print(f"Benchmark report written: {report_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
