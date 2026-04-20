"""Tests locking event_publisher integration added in 2026-04-15:
  - WALLET_COPY_WALLETS_UPDATE published after _rescore_and_update_tracked()
  - WALLET_COPY_POSITIONS_UPDATE published after position open
  - WALLET_COPY_POSITIONS_UPDATE published after settle (_settle_position_once)
  - WALLET_COPY_POSITIONS_UPDATE published after unresolved reconcile
"""
from __future__ import annotations

import asyncio
from datetime import timedelta
from types import SimpleNamespace
from typing import Any

from src.btc_auto.executor import Position
from src.btc_auto.wallet_copy.models import NewPositionEvent, WalletCopyConfig, WalletProfile, utc_now
from src.btc_auto.wallet_copy.query_models import PageSnapshot, TableFilter
from src.btc_auto.wallet_copy.runtime import (
    WalletCopyRuntime,
    _EVENT_POSITIONS_UPDATE,
    _EVENT_WALLETS_UPDATE,
)


# ---------------------------------------------------------------------------
# Fakes (minimal, scoped to these tests)
# ---------------------------------------------------------------------------


class _FakeRepo:
    def __init__(self) -> None:
        self.open_calls = 0
        self.close_calls = 0
        self.unresolved: list[dict[str, Any]] = []
        self._position_rows: list[dict[str, Any]] = [
            {
                "market_id": "m1",
                "side": "YES",
                "stake_usdc": 20.0,
                "wallet": "0xwallet",
                "status": "PENDING",
                "opened_at": "2026-01-01T00:00:00+00:00",
                "closes_at": "2026-01-01T01:00:00+00:00",
                "pnl_usdc": None,
            }
        ]
        self._profiles = [
            WalletProfile(
                address="0x1",
                total_trades=50,
                win_rate=0.8,
                roi_90d=0.5,
                market_diversity=5,
                last_active_at=utc_now() - timedelta(days=1),
                first_seen_at=utc_now() - timedelta(days=90),
            )
        ]
        self._sync_wallet_rows()

    def _sync_wallet_rows(self) -> None:
        self._wallet_rows = [
            {
                "address": profile.address,
                "score": float(profile.score),
                "win_rate": float(profile.win_rate),
                "roi_90d": float(profile.roi_90d),
                "total_trades": int(profile.total_trades),
                "tracked": str(profile.is_tracked).upper() == "TRUE",
                "disqualified": bool(profile.is_disqualified),
                "reason": profile.disqualify_reason or "",
            }
            for profile in self._profiles
        ]

    # wallet_profiles
    def list_all_wallet_profiles(self) -> list[WalletProfile]:
        return list(self._profiles)

    def upsert_wallet_profile(self, profile: WalletProfile) -> None:
        for index, existing in enumerate(self._profiles):
            if existing.address == profile.address:
                self._profiles[index] = profile
                self._sync_wallet_rows()
                return
        self._profiles.append(profile)
        self._sync_wallet_rows()

    # copy_positions
    def record_copy_position_open(self, *, event: Any, position: Any) -> None:
        self.open_calls += 1

    def close_copy_position(self, *, order_id: str, pnl_usdc: float) -> None:
        self.close_calls += 1

    def add_to_unresolved_queue(self, position: dict[str, Any]) -> None:
        self.unresolved.append(position)

    def get_unresolved_positions(self) -> list[dict[str, Any]]:
        return list(self.unresolved)

    def remove_from_unresolved_queue(self, order_id: str) -> None:
        self.unresolved = [p for p in self.unresolved if str(p.get("order_id")) != order_id]

    def get_copy_positions_snapshot(self) -> list[dict[str, Any]]:
        return [{"market_id": "m1", "status": "PENDING", "sk": "#POS", "opened_at": "2026-01-01T00:00:00"}]

    def query_wallets_page(self, query: Any) -> PageSnapshot:
        total = len(self._wallet_rows)
        return PageSnapshot(
            items=list(self._wallet_rows),
            total=total,
            page=int(getattr(query, "page", 1) or 1),
            page_size=int(getattr(query, "page_size", 50) or 50),
            has_more=False,
            sort=tuple(getattr(query, "sort", ()) or ()),
            filter=getattr(query, "filter", None) or TableFilter(),
        )

    def query_positions_page(self, query: Any) -> PageSnapshot:
        total = len(self._position_rows)
        return PageSnapshot(
            items=list(self._position_rows),
            total=total,
            page=int(getattr(query, "page", 1) or 1),
            page_size=int(getattr(query, "page_size", 50) or 50),
            has_more=False,
            sort=tuple(getattr(query, "sort", ()) or ()),
            filter=getattr(query, "filter", None) or TableFilter(),
        )


class _FakeScanner:
    def __init__(
        self,
        *,
        repo: _FakeRepo | None = None,
        bootstrap_result: int = 0,
        daily_profiles: list[WalletProfile] | None = None,
        daily_error: Exception | None = None,
    ) -> None:
        self._repo = repo
        self._bootstrap_result = bootstrap_result
        self._daily_profiles = list(daily_profiles or [])
        self._daily_error = daily_error
        self.bootstrap_calls = 0
        self.daily_calls = 0

    async def bootstrap(self, *, limit: int = 500) -> int:
        _ = limit
        self.bootstrap_calls += 1
        return self._bootstrap_result

    async def daily_rescan(self, *, limit: int = 500) -> list[str]:
        _ = limit
        self.daily_calls += 1
        if self._daily_error is not None:
            raise self._daily_error
        if self._repo is not None:
            for profile in self._daily_profiles:
                self._repo.upsert_wallet_profile(profile)
        return [profile.address for profile in self._daily_profiles]


class _FakeMonitor:
    async def run(self) -> None:
        while True:
            await asyncio.sleep(3600)

    def stop(self) -> None:
        pass


class _FakeSignalGenerator:
    def __init__(self, event: NewPositionEvent | None) -> None:
        self._event = event

    async def next_signal(self) -> NewPositionEvent | None:
        event = self._event
        self._event = None
        return event


class _FakeDecision:
    def __init__(self, position: Position | None) -> None:
        self._position = position

    async def decide_and_execute(self, *, event: Any, session: Any) -> Position | None:
        _ = (event, session)
        return self._position


class _FakeSessionManager:
    def __init__(self) -> None:
        self.state = SimpleNamespace(
            status="IDLE",
            active_position=None,
            capital_current=300.0,
        )
        self.trade_results: list[float] = []

    def get_state(self) -> Any:
        return self.state

    def start_session(self, capital: float, tp_pct: float, sl_pct: float, config_snapshot: Any = None) -> None:
        self.state.status = "RUNNING"

    def set_active_position(self, payload: dict[str, Any]) -> None:
        self.state.active_position = payload

    def clear_active_position(self) -> None:
        self.state.active_position = None

    def on_trade_result(self, pnl: float) -> str | None:
        self.trade_results.append(pnl)
        return None


class _FakeExecutor:
    def __init__(self, pnl: float | None = None) -> None:
        self._pnl = pnl

    async def get_position_result(self, position: Any) -> float | None:
        return self._pnl


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _config() -> WalletCopyConfig:
    return WalletCopyConfig.from_mapping({"enabled": True, "dynamodb_table_prefix": "copy-trade"})


def _event_obj() -> NewPositionEvent:
    return NewPositionEvent(
        wallet_address="0xwallet",
        market_id="m1",
        token_id="t1",
        side="YES",
        size_usdc=1000.0,
        entry_price=0.6,
        detected_at=utc_now(),
        wallet_score=80.0,
        resolve_time=utc_now() + timedelta(hours=4),
    )


def _position_obj() -> Position:
    return Position(
        market_id="m1",
        outcome="YES",
        amount_usdc=20.0,
        entry_price=0.61,
        closes_at=utc_now() + timedelta(hours=4),
        order_id="oid-1",
        status="PENDING",
    )


def _build_runtime(
    *,
    signal_event: NewPositionEvent | None = None,
    decision_position: Position | None = None,
    executor_pnl: float | None = None,
    published: list[tuple[str, Any]],
    scanner: _FakeScanner | None = None,
) -> tuple[WalletCopyRuntime, _FakeRepo, _FakeSessionManager]:
    repo = _FakeRepo()
    session = _FakeSessionManager()
    session.start_session(300.0, 10.0, 10.0)

    def _publisher(event: str, payload: Any) -> None:
        published.append((event, payload))

    runtime = WalletCopyRuntime(
        config=_config(),
        repo=repo,
        scanner=scanner or _FakeScanner(repo=repo),
        monitor=_FakeMonitor(),
        signal_generator=_FakeSignalGenerator(signal_event),
        decision_engine=_FakeDecision(decision_position),
        session_manager=session,
        executor=_FakeExecutor(pnl=executor_pnl),
        event_publisher=_publisher,
    )
    return runtime, repo, session


# ---------------------------------------------------------------------------
# Tests — WALLET_COPY_WALLETS_UPDATE
# ---------------------------------------------------------------------------


def test_rescore_publishes_wallets_update_event() -> None:
    published: list[tuple[str, Any]] = []
    runtime, repo, _ = _build_runtime(published=published)

    runtime._rescore_and_update_tracked()

    event_names = [name for name, _ in published]
    assert _EVENT_WALLETS_UPDATE in event_names


def test_rescore_wallets_update_payload_has_wallets_list() -> None:
    published: list[tuple[str, Any]] = []
    runtime, _, _ = _build_runtime(published=published)

    runtime._rescore_and_update_tracked()

    wallets_events = [(n, p) for n, p in published if n == _EVENT_WALLETS_UPDATE]
    assert len(wallets_events) >= 1
    payload = wallets_events[-1][1]
    assert isinstance(payload.get("wallets"), list)


def test_startup_hydration_rescans_existing_profiles_before_first_snapshot() -> None:
    published: list[tuple[str, Any]] = []
    repo = _FakeRepo()
    scanner = _FakeScanner(
        repo=repo,
        daily_profiles=[
            WalletProfile(
                address="0x2",
                total_trades=42,
                win_rate=0.73,
                roi_90d=0.31,
                market_diversity=6,
                last_active_at=utc_now() - timedelta(days=1),
                first_seen_at=utc_now() - timedelta(days=60),
            ),
            WalletProfile(
                address="0x3",
                total_trades=36,
                win_rate=0.69,
                roi_90d=0.28,
                market_diversity=4,
                last_active_at=utc_now() - timedelta(days=2),
                first_seen_at=utc_now() - timedelta(days=70),
            ),
        ],
    )
    session = _FakeSessionManager()
    session.start_session(300.0, 10.0, 10.0)

    runtime = WalletCopyRuntime(
        config=_config(),
        repo=repo,
        scanner=scanner,
        monitor=_FakeMonitor(),
        signal_generator=_FakeSignalGenerator(None),
        decision_engine=_FakeDecision(None),
        session_manager=session,
        executor=_FakeExecutor(pnl=None),
        event_publisher=lambda event, payload: published.append((event, payload)),
    )

    summary = asyncio.run(runtime._hydrate_wallet_profiles_on_startup())

    wallets_events = [payload for name, payload in published if name == _EVENT_WALLETS_UPDATE]
    assert summary == {"wallets_seeded": 0, "wallets_rescanned": 2}
    assert scanner.bootstrap_calls == 1
    assert scanner.daily_calls == 1
    assert wallets_events[-1]["total"] == 3
    assert len(wallets_events[-1]["wallets"]) == 3


def test_startup_hydration_surfaces_rescan_failures_to_wallet_copy_log() -> None:
    published: list[tuple[str, Any]] = []
    scanner = _FakeScanner(daily_error=RuntimeError("dune unavailable"))
    runtime, _, _ = _build_runtime(published=published, scanner=scanner)

    summary = asyncio.run(runtime._hydrate_wallet_profiles_on_startup())

    log_events = [
        payload
        for name, payload in published
        if name == "LOG_LINE" and payload.get("scope") == "wallet_copy"
    ]
    assert summary == {"wallets_seeded": 0, "wallets_rescanned": 0}
    assert scanner.daily_calls == 1
    assert any("startup rescan failed" in str(payload.get("message") or "") for payload in log_events)


# ---------------------------------------------------------------------------
# Tests — WALLET_COPY_POSITIONS_UPDATE after position open
# ---------------------------------------------------------------------------


def test_position_open_publishes_positions_update() -> None:
    published: list[tuple[str, Any]] = []
    runtime, _, _ = _build_runtime(
        signal_event=_event_obj(),
        decision_position=_position_obj(),
        published=published,
    )

    asyncio.run(runtime._process_entry_once())

    event_names = [name for name, _ in published]
    assert _EVENT_POSITIONS_UPDATE in event_names


def test_position_open_positions_update_payload_has_positions_list() -> None:
    published: list[tuple[str, Any]] = []
    runtime, _, _ = _build_runtime(
        signal_event=_event_obj(),
        decision_position=_position_obj(),
        published=published,
    )

    asyncio.run(runtime._process_entry_once())

    pos_events = [(n, p) for n, p in published if n == _EVENT_POSITIONS_UPDATE]
    assert len(pos_events) >= 1
    payload = pos_events[-1][1]
    assert isinstance(payload.get("positions"), list)


# ---------------------------------------------------------------------------
# Tests — WALLET_COPY_POSITIONS_UPDATE after settle
# ---------------------------------------------------------------------------


def test_settle_position_publishes_positions_update() -> None:
    published: list[tuple[str, Any]] = []
    runtime, _, _ = _build_runtime(published=published)

    runtime._settle_position_once(order_id="oid-1", pnl_usdc=5.0, source="test")

    event_names = [name for name, _ in published]
    assert _EVENT_POSITIONS_UPDATE in event_names


def test_settle_position_idempotent_no_double_publish() -> None:
    """Second call with same order_id is a no-op — no second publish."""
    published: list[tuple[str, Any]] = []
    runtime, _, _ = _build_runtime(published=published)

    runtime._settle_position_once(order_id="oid-1", pnl_usdc=5.0, source="test")
    count_after_first = sum(1 for n, _ in published if n == _EVENT_POSITIONS_UPDATE)

    runtime._settle_position_once(order_id="oid-1", pnl_usdc=5.0, source="test")
    count_after_second = sum(1 for n, _ in published if n == _EVENT_POSITIONS_UPDATE)

    assert count_after_second == count_after_first  # no extra publish


# ---------------------------------------------------------------------------
# Tests — WALLET_COPY_POSITIONS_UPDATE after unresolved reconcile
# ---------------------------------------------------------------------------


def test_reconcile_publishes_positions_update_when_settled() -> None:
    published: list[tuple[str, Any]] = []
    runtime, repo, session = _build_runtime(executor_pnl=3.0, published=published)
    repo.unresolved.append({
        "market_id": "m1",
        "outcome": "YES",
        "amount_usdc": 20.0,
        "entry_price": 0.61,
        "closes_at": (utc_now() - timedelta(hours=1)).isoformat(),
        "order_id": "oid-unresolved",
        "status": "PENDING",
    })

    asyncio.run(runtime._reconcile_unresolved_positions())

    event_names = [name for name, _ in published]
    assert _EVENT_POSITIONS_UPDATE in event_names


def test_reconcile_no_publish_when_nothing_settles() -> None:
    """No POSITIONS_UPDATE if no unresolved positions settle."""
    published: list[tuple[str, Any]] = []
    runtime, _, _ = _build_runtime(executor_pnl=None, published=published)  # pnl=None → not yet resolved

    asyncio.run(runtime._reconcile_unresolved_positions())

    event_names = [name for name, _ in published]
    assert _EVENT_POSITIONS_UPDATE not in event_names
