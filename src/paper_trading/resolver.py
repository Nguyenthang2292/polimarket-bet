from __future__ import annotations

from collections import defaultdict
import threading
from typing import Any

import httpx
import structlog

from src.config import settings
from src.gui.event_bus import AppEventBus
from src.paper_trading.event_helpers import publish_paper_log_line, publish_paper_status
from src.paper_trading.models import (
    PaperPosition,
    PaperPositionState,
    PaperPriceSnapshot,
    PaperResolveOutcome,
    utc_now,
)
from src.paper_trading.repository import PaperRepository
from src.paper_trading.session import PaperSessionManager

logger = structlog.get_logger()

GAMMA_BASE_URL = "https://gamma-api.polymarket.com"


class PaperMarketResolver:
    def __init__(
        self,
        session_manager: PaperSessionManager,
        repository: PaperRepository,
        event_bus: AppEventBus,
        interval_sec: int,
        gamma_base_url: str = GAMMA_BASE_URL,
    ) -> None:
        self._session_manager = session_manager
        self._repository = repository
        self._event_bus = event_bus
        self._interval_sec = interval_sec
        self._gamma_base_url = gamma_base_url.rstrip("/")
        self._stop_event = threading.Event()
        self._wake_event = threading.Event()
        self._scan_enabled = bool(settings.paper_mode)
        self._thread_started = False
        self._thread = threading.Thread(target=self._loop, daemon=True)

    def start(self) -> None:
        if self._thread.is_alive():
            self._wake_event.set()
            return
        publish_paper_status(
            self._event_bus,
            source="resolver",
            scope="engine",
            state="RUNNING" if self._scan_enabled and settings.paper_mode else "STOPPED",
            reason="resolver thread starting" if self._scan_enabled and settings.paper_mode else "paper mode disabled",
        )
        publish_paper_log_line(
            self._event_bus,
            source="resolver",
            message="paper resolver starting",
            interval_sec=self._interval_sec,
            paper_mode=settings.paper_mode,
        )
        self._thread_started = True
        self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        self._wake_event.set()
        publish_paper_log_line(
            self._event_bus,
            source="resolver",
            level="info",
            message="paper resolver stopping",
            state="STOPPED",
        )
        publish_paper_status(
            self._event_bus,
            source="resolver",
            scope="engine",
            state="STOPPED",
            reason="resolver thread stopping",
        )
        if self._thread_started:
            self._thread.join(timeout=5)

    def set_scan_enabled(self, enabled: bool) -> None:
        self._scan_enabled = bool(enabled)
        publish_paper_status(
            self._event_bus,
            source="resolver",
            scope="engine",
            state="RUNNING" if self._scan_enabled and settings.paper_mode else "STOPPED",
            reason="resolver scan enabled" if self._scan_enabled else "resolver scan disabled",
        )
        publish_paper_status(
            self._event_bus,
            source="resolver",
            scope="scan",
            state="IDLE" if self._scan_enabled and settings.paper_mode else "STOPPED",
            reason="resolver waiting for next scan" if self._scan_enabled else "resolver paused",
        )
        publish_paper_log_line(
            self._event_bus,
            source="resolver",
            message="paper resolver scan started" if self._scan_enabled else "paper resolver scan stopped",
            state="RUNNING" if self._scan_enabled and settings.paper_mode else "STOPPED",
        )
        self._wake_event.set()

    def is_scan_enabled(self) -> bool:
        return bool(self._scan_enabled)

    def _loop(self) -> None:
        while not self._stop_event.is_set():
            if not self._scan_enabled:
                self._wake_event.wait(0.25)
                self._wake_event.clear()
                continue
            try:
                self._run_cycle()
            except Exception as exc:
                logger.warning("paper.resolver_cycle_failed", error=str(exc))
                publish_paper_status(
                    self._event_bus,
                    source="resolver",
                    scope="scan",
                    state="ERROR",
                    reason="paper resolver cycle failed",
                    error=str(exc),
                )
                publish_paper_log_line(
                    self._event_bus,
                    source="resolver",
                    level="warning",
                    message="paper resolver cycle failed",
                    state="ERROR",
                    error=str(exc),
                )
            self._wake_event.wait(self._interval_sec)
            self._wake_event.clear()

    def _run_cycle(self) -> None:
        if not settings.paper_mode or not self._scan_enabled:
            return

        open_positions = self._repository.list_open_positions()
        active_session = self._session_manager.get_active_session()
        publish_paper_status(
            self._event_bus,
            source="resolver",
            scope="scan",
            state="SCANNING" if open_positions else "IDLE",
            session_id=getattr(active_session, "session_id", None),
            open_positions=len(open_positions),
            reason="paper scan cycle started" if open_positions else "no open positions",
        )
        publish_paper_log_line(
            self._event_bus,
            source="resolver",
            message="paper scan cycle started",
            open_positions=len(open_positions),
            session_id=getattr(active_session, "session_id", None),
        )
        if not open_positions:
            publish_paper_log_line(
                self._event_bus,
                source="resolver",
                message="paper scan cycle idle",
                state="IDLE",
                open_positions=0,
                session_id=getattr(active_session, "session_id", None),
            )
            return

        markets = self._fetch_markets(open_positions)
        publish_paper_log_line(
            self._event_bus,
            source="resolver",
            message="paper markets fetched",
            market_count=len(markets),
        )
        for position in open_positions:
            if position.market_id in markets:
                self._event_bus.publish(
                    "PAPER_SIGNAL_EVENT",
                    {
                        "market_id": position.market_id,
                        "phase": "SCANNING",
                        "action": None,
                        "confidence_score": None,
                        "predicted_yes_probability": None,
                        "agreement_ratio": None,
                        "source_quality": None,
                        "profile": None,
                        "reasons": [],
                        "summary": "candidate detected",
                        "timestamp": utc_now().isoformat(),
                    },
                )
        self._update_snapshots(open_positions, markets)
        self._resolve_positions(open_positions, markets)

        active_session = self._session_manager.get_active_session()
        active_positions = self._repository.list_open_positions(session_id=active_session.session_id)
        self._event_bus.publish(
            "PAPER_DATA_UPDATED",
            {
                "session": active_session.model_dump(),
                "open_positions": [item.model_dump() for item in active_positions],
            },
        )
        publish_paper_status(
            self._event_bus,
            source="resolver",
            scope="scan",
            state="IDLE",
            session_id=active_session.session_id,
            open_positions=len(active_positions),
            market_count=len(markets),
        )
        publish_paper_log_line(
            self._event_bus,
            source="resolver",
            message="paper scan cycle completed",
            state="IDLE",
            session_id=active_session.session_id,
            open_positions=len(active_positions),
            market_count=len(markets),
        )

    def _fetch_markets(self, positions: list[PaperPosition]) -> dict[str, dict[str, Any]]:
        market_ids = sorted({position.market_id for position in positions})
        results: dict[str, dict[str, Any]] = {}
        with httpx.Client(timeout=10.0) as client:
            for market_id in market_ids:
                try:
                    response = client.get(f"{self._gamma_base_url}/markets/{market_id}")
                    if response.status_code != 200:
                        logger.warning(
                            "paper.market_fetch_failed",
                            market_id=market_id,
                            status_code=response.status_code,
                        )
                        continue
                    payload = response.json()
                    if isinstance(payload, dict):
                        results[market_id] = payload
                except Exception as exc:
                    logger.warning("paper.market_fetch_error", market_id=market_id, error=str(exc))
        return results

    def _update_snapshots(self, positions: list[PaperPosition], markets: dict[str, dict[str, Any]]) -> None:
        now = utc_now()
        seen_market_ids: set[str] = set()
        price_by_market: dict[str, tuple[float | None, float | None, float | None, float | None]] = {}
        for position in positions:
            market = markets.get(position.market_id)
            if not market:
                continue

            if position.market_id not in seen_market_ids:
                seen_market_ids.add(position.market_id)
                price_by_market[position.market_id] = self._extract_prices(market)
                yes_price, no_price, mid_price, liquidity = price_by_market[position.market_id]
                snapshot = PaperPriceSnapshot(
                    market_id=position.market_id,
                    yes_price=yes_price,
                    no_price=no_price,
                    mid_price=mid_price,
                    liquidity=liquidity,
                    snapshot_at=now,
                    ttl=int(now.timestamp()) + settings.paper_data_ttl_days * 86400,
                )
                self._repository.save_price_snapshot(snapshot)

            if position.market_id not in price_by_market:
                price_by_market[position.market_id] = self._extract_prices(market)
            yes_price, no_price, _, _ = price_by_market[position.market_id]
            current_price = yes_price if position.side == "YES" else no_price
            if current_price is None:
                continue
            position.current_price = current_price
            position.unrealized_pnl = (position.shares * current_price) - position.stake_usdc
            self._repository.save_position(position)

    def _resolve_positions(self, positions: list[PaperPosition], markets: dict[str, dict[str, Any]]) -> None:
        by_market: dict[str, list[PaperPosition]] = defaultdict(list)
        for position in positions:
            by_market[position.market_id].append(position)

        now = utc_now()
        for market_id, market_positions in by_market.items():
            market = markets.get(market_id)
            if not market:
                continue
            if not self._is_resolved(market):
                continue

            resolved_side = self._extract_resolved_side(market)
            if resolved_side is None:
                continue

            for position in market_positions:
                exit_price = 1.0 if position.side == resolved_side else 0.0
                pnl_realized = (position.shares * exit_price) - position.stake_usdc
                if pnl_realized > 0:
                    outcome = PaperResolveOutcome.WIN
                elif pnl_realized < 0:
                    outcome = PaperResolveOutcome.LOSS
                else:
                    outcome = PaperResolveOutcome.PUSH

                position.state = PaperPositionState.RESOLVED
                position.exit_price = exit_price
                position.pnl_realized = pnl_realized
                position.resolve_outcome = outcome
                position.resolve_result = resolved_side
                position.current_price = exit_price
                position.unrealized_pnl = 0.0
                position.closed_at = now
                position.resolved_at = now
                self._repository.save_position(position)

                session = self._session_manager.record_resolution(
                    stake_usdc=position.stake_usdc,
                    pnl_realized=pnl_realized,
                    win=(outcome == PaperResolveOutcome.WIN),
                    session_id=position.session_id,
                )

                self._event_bus.publish(
                    "PAPER_RESOLVED",
                    {
                        "market_id": position.market_id,
                        "position_id": position.position_id,
                        "session_id": position.session_id,
                        "pnl_realized": pnl_realized,
                        "outcome": outcome.value,
                        "resolved_side": resolved_side,
                        "current_bankroll": session.current_bankroll,
                    },
                )
                _publish_paper_log_line(
                    self._event_bus,
                    source="resolver",
                    message="paper position resolved",
                    state="IDLE",
                    market_id=position.market_id,
                    position_id=position.position_id,
                    pnl_realized=pnl_realized,
                    outcome=outcome.value,
                    resolved_side=resolved_side,
                )
                logger.info(
                    "paper_position_resolved",
                    market_id=position.market_id,
                    position_id=position.position_id,
                    pnl_realized=pnl_realized,
                    outcome=outcome.value,
                )

    @staticmethod
    def _to_float(value: Any) -> float | None:
        try:
            if value is None:
                return None
            return float(value)
        except (TypeError, ValueError):
            return None

    def _extract_prices(self, market: dict[str, Any]) -> tuple[float | None, float | None, float | None, float | None]:
        best_bid = self._to_float(market.get("bestBid"))
        best_ask = self._to_float(market.get("bestAsk"))
        liquidity = self._to_float(market.get("liquidity"))

        yes_price = best_ask if best_ask is not None else best_bid
        if yes_price is not None:
            yes_price = min(max(yes_price, 0.0), 1.0)
            no_price = 1.0 - yes_price
        else:
            no_price = None

        mid_price = None
        if best_bid is not None and best_ask is not None:
            mid_price = (best_bid + best_ask) / 2.0
        elif yes_price is not None:
            mid_price = yes_price

        return yes_price, no_price, mid_price, liquidity

    @staticmethod
    def _is_resolved(market: dict[str, Any]) -> bool:
        if bool(market.get("resolved")) or bool(market.get("isResolved")):
            return True
        status = str(market.get("status", "")).strip().lower()
        if status in {"resolved", "closed", "finalized"}:
            return True
        return False

    @staticmethod
    def _extract_resolved_side(market: dict[str, Any]) -> str | None:
        candidates = [
            market.get("resolution"),
            market.get("outcome"),
            market.get("result"),
            market.get("winner"),
            market.get("winningOutcome"),
        ]
        for candidate in candidates:
            if candidate is None:
                continue
            value = str(candidate).strip().upper()
            if value in {"YES", "Y", "1", "TRUE"}:
                return "YES"
            if value in {"NO", "N", "0", "FALSE"}:
                return "NO"
        return None
