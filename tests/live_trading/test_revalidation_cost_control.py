from __future__ import annotations

from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from src.config import settings
from src.events.schemas import MarketCandidateEvent, utc_now
from src.live_trading import revalidation_service as revalidation_module
from src.live_trading.revalidation_service import PositionThesisRevalidationService
from src.pipeline.thesis_evaluator import CachedThesisRevalidationResult


def _candidate() -> MarketCandidateEvent:
    return MarketCandidateEvent(
        market_id="mkt-001",
        condition_id="cond-001",
        token_yes="yes-token",
        token_no="no-token",
        sport="soccer",
        resolve_time=utc_now() + timedelta(hours=1),
        spread=0.02,
        liquidity=50_000.0,
        volume=10_000.0,
        implied_prob_yes=0.55,
    )


def _tracked_row(*, last_revalidated_at: str | None = None) -> dict[str, object]:
    return {
        "id": "row-001",
        "token_id": "yes-token",
        "market_id": "mkt-001",
        "side": "YES",
        "created_at": (utc_now() - timedelta(hours=2)).isoformat(),
        "last_revalidated_at": last_revalidated_at,
        "fill_price": 0.50,
        "fill_size": 10.0,
        "stake_usdc": 5.0,
        "p_market": 0.50,
        "p_model": 0.62,
        "ev_per_share": 0.05,
        "entry_probability_source": "raw",
        "entry_confidence_score": 0.75,
        "entry_agreement_ratio": 0.70,
        "entry_source_quality": 0.80,
        "entry_edge_score": 0.12,
        "entry_final_confidence": 0.72,
    }


class _MarketClient:
    async def fetch_sports_markets(self) -> list[MarketCandidateEvent]:
        return [_candidate()]


def _service(
    *,
    row: dict[str, object],
    evaluator_result: CachedThesisRevalidationResult,
    min_recheck_sec: int = 900,
    token_closing: bool = False,
    market_closing: bool = False,
) -> tuple[PositionThesisRevalidationService, MagicMock, MagicMock, MagicMock]:
    ledger = MagicMock()
    ledger.list_tracked_open_positions.return_value = [row]

    position_provider = MagicMock()
    position_provider.sync_positions.return_value = [
        SimpleNamespace(token_id="yes-token", best_bid=0.70, mark_price=0.70, net_qty=10.0)
    ]

    evaluator = MagicMock()
    evaluator.evaluate.return_value = evaluator_result

    close_executor = MagicMock()
    close_executor.close_position = AsyncMock(
        return_value=SimpleNamespace(success=True, order_id="ord-001", error=None)
    )

    close_coordinator = MagicMock()
    close_coordinator.is_token_closing.return_value = token_closing
    close_coordinator.is_market_closing.return_value = market_closing
    close_coordinator.try_acquire.return_value = True

    service = PositionThesisRevalidationService(
        ledger=ledger,
        evaluator=evaluator,
        position_provider=position_provider,
        close_executor=close_executor,
        close_coordinator=close_coordinator,
        market_client=_MarketClient(),
        poll_interval_sec=60,
        min_age_sec=60,
        max_per_cycle=5,
        min_recheck_sec=min_recheck_sec,
        require_complete_entry_snapshot=True,
    )
    return service, ledger, evaluator, close_executor


@pytest.mark.asyncio
async def test_shadow_only_revalidation_records_would_close_without_executing_close(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "position_revalidation_enabled", True)
    monkeypatch.setattr(settings, "position_revalidation_shadow_only", True)
    monkeypatch.setattr(settings, "position_revalidation_allow_stale_quote_close", True)
    monkeypatch.setattr(settings, "position_revalidation_slippage_reserve_pct", 0.0)
    monkeypatch.setattr(settings, "position_revalidation_min_pnl_usdc", 0.01)
    monkeypatch.setattr(settings, "position_revalidation_min_pnl_pct", 0.01)

    service, ledger, evaluator, close_executor = _service(
        row=_tracked_row(),
        evaluator_result=CachedThesisRevalidationResult(
            approved=False,
            reason="edge_decay_gate_failed",
            failed_gate="edge_decay",
        ),
    )

    await service.revalidate_once()

    evaluator.evaluate.assert_called_once()
    close_executor.close_position.assert_not_called()
    ledger.record_revalidation.assert_any_call("row-001", "WOULD_CLOSE", "edge_decay_gate_failed")


@pytest.mark.asyncio
async def test_revalidation_min_recheck_skips_evaluation_and_logs_zero_llm_calls(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "position_revalidation_enabled", True)
    monkeypatch.setattr(settings, "position_revalidation_shadow_only", False)
    monkeypatch.setattr(settings, "position_revalidation_allow_stale_quote_close", True)
    monkeypatch.setattr(settings, "position_revalidation_slippage_reserve_pct", 0.0)
    monkeypatch.setattr(settings, "position_revalidation_min_pnl_usdc", 0.01)
    monkeypatch.setattr(settings, "position_revalidation_min_pnl_pct", 0.01)

    log_info = MagicMock()
    monkeypatch.setattr(
        revalidation_module,
        "logger",
        SimpleNamespace(info=log_info, error=MagicMock()),
    )

    service, _, evaluator, close_executor = _service(
        row=_tracked_row(last_revalidated_at=utc_now().isoformat()),
        evaluator_result=CachedThesisRevalidationResult(approved=True, reason="thesis_valid_entry_snapshot"),
        min_recheck_sec=900,
    )

    await service.revalidate_once()

    evaluator.evaluate.assert_not_called()
    close_executor.close_position.assert_not_called()
    assert any(
        call.args
        and call.args[0] == "position_revalidation.llm_calls_total"
        and call.kwargs.get("total") == 0
        for call in log_info.call_args_list
    )


@pytest.mark.asyncio
async def test_non_shadow_revalidation_executes_close_when_thesis_fails(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "position_revalidation_enabled", True)
    monkeypatch.setattr(settings, "position_revalidation_shadow_only", False)
    monkeypatch.setattr(settings, "position_revalidation_allow_stale_quote_close", True)
    monkeypatch.setattr(settings, "position_revalidation_slippage_reserve_pct", 0.0)
    monkeypatch.setattr(settings, "position_revalidation_min_pnl_usdc", 0.01)
    monkeypatch.setattr(settings, "position_revalidation_min_pnl_pct", 0.01)
    monkeypatch.setattr(settings, "position_revalidation_close_reason", "thesis_revalidation_failed_profit_exit")

    service, ledger, evaluator, close_executor = _service(
        row=_tracked_row(),
        evaluator_result=CachedThesisRevalidationResult(
            approved=False,
            reason="edge_reversal_gate_failed",
            failed_gate="edge_reversal",
        ),
    )

    await service.revalidate_once()

    evaluator.evaluate.assert_called_once()
    close_executor.close_position.assert_awaited_once()
    ledger.record_early_close.assert_called_once()


@pytest.mark.asyncio
async def test_revalidation_skips_already_closing_position_before_evaluation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "position_revalidation_enabled", True)
    monkeypatch.setattr(settings, "position_revalidation_shadow_only", False)

    service, _, evaluator, close_executor = _service(
        row=_tracked_row(),
        evaluator_result=CachedThesisRevalidationResult(approved=True, reason="thesis_valid_entry_snapshot"),
        token_closing=True,
    )

    await service.revalidate_once()

    evaluator.evaluate.assert_not_called()
    close_executor.close_position.assert_not_called()


@pytest.mark.asyncio
async def test_revalidation_emits_snapshot_loaded_and_uuid_idempotency_key(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "position_revalidation_enabled", True)
    monkeypatch.setattr(settings, "position_revalidation_shadow_only", False)
    monkeypatch.setattr(settings, "position_revalidation_allow_stale_quote_close", True)
    monkeypatch.setattr(settings, "position_revalidation_slippage_reserve_pct", 0.0)
    monkeypatch.setattr(settings, "position_revalidation_min_pnl_usdc", 0.01)
    monkeypatch.setattr(settings, "position_revalidation_min_pnl_pct", 0.01)
    monkeypatch.setattr(revalidation_module.uuid, "uuid4", lambda: SimpleNamespace(hex="abcdef1234567890"))

    log_info = MagicMock()
    monkeypatch.setattr(
        revalidation_module,
        "logger",
        SimpleNamespace(info=log_info, error=MagicMock()),
    )

    service, _, _, close_executor = _service(
        row=_tracked_row(),
        evaluator_result=CachedThesisRevalidationResult(
            approved=False,
            reason="edge_decay_gate_failed",
            failed_gate="edge_decay",
        ),
    )

    await service.revalidate_once()

    assert any(call.args and call.args[0] == "position_revalidation.snapshot_loaded" for call in log_info.call_args_list)
    close_executor.close_position.assert_awaited_once()
    assert close_executor.close_position.await_args.kwargs["idempotency_key"] == "reval-yes-token-abcdef123456"
